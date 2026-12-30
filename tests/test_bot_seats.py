"""Bot seats: an outside AI agent plays a promoter seat with a token the host hands out."""

import contextvars
import json
import os
import re
import sys

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import bot_seat_service as bots
from game_service import llm_policy
from models.db_models import Base
from models.game_models import BotSeatDB, GameFederationDB, UserDB, WorldDB

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import llmfed_mcp  # noqa: E402


@pytest_asyncio.fixture
async def env(tmp_path, monkeypatch):
    db_path = tmp_path / "bots.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine, autoflush=False)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    with sessions.begin() as db:
        for uid in ("host", "guest"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)

    def call(method, path, who=None, token=None, **kw):
        headers = {}
        if who:
            headers["Authorization"] = f"Bearer {create_access_token({'sub': who})}"
        if token:
            headers["X-Bot-Token"] = token
        return client.request(method, path, headers=headers, **kw)

    try:
        yield call, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def _world(call, multiplayer=False, max_players=1):
    response = call("POST", "/game/new-game", who="host", json={
        "world": {"name": "Botland", "is_multiplayer": multiplayer, "max_players": max_players},
        "player": {"player_type": "promoter", "federation_name": "Host Wrestling"},
    })
    assert response.status_code == 201, response.text
    return response.json()["world_id"]


def _bot(call, world_id, name="Robo"):
    response = call("POST", f"/game/worlds/{world_id}/bots", who="host", json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def _host_federation(sessions, world_id):
    with sessions() as db:
        bot_feds = {s.player_id for s in db.query(BotSeatDB).all()}
        from models.game_models import PlayerDB
        player = db.query(PlayerDB).filter(PlayerDB.world_id == world_id, PlayerDB.user_id == "host").one()
        assert player.id not in bot_feds
        return player.federation_id


def test_host_adds_a_bot_and_sees_its_token_once(env):
    call, sessions = env
    world_id = _world(call)
    made = _bot(call, world_id)
    token = made["token"]
    assert token.startswith(bots.TOKEN_PREFIX) and len(token) > 30
    assert made["bot"]["federation_name"] == "Robo Wrestling"
    assert made["connect"]["header"] == "X-Bot-Token"

    listed = call("GET", f"/game/worlds/{world_id}/bots", who="host").json()
    assert listed["uses_world_ai"] is False
    assert [b["name"] for b in listed["bots"]] == ["Robo"]
    assert token not in json.dumps(listed)  # only the hint, never the token again
    with sessions() as db:
        seat = db.query(BotSeatDB).one()
        assert seat.token_hash != token and seat.token_hash == bots.hash_token(token)
        assert db.get(GameFederationDB, made["bot"]["federation_id"]).is_npc is False
        assert db.get(WorldDB, world_id).max_players == 2  # a solo world grows a seat for the bot


def test_only_the_host_manages_bots(env):
    call, _ = env
    world_id = _world(call)
    assert call("GET", f"/game/worlds/{world_id}/bots", who="guest").status_code == 404
    assert call("POST", f"/game/worlds/{world_id}/bots", who="guest", json={"name": "X"}).status_code == 404
    assert call("PUT", f"/game/worlds/{world_id}/bot-settings", who="guest",
                json={"uses_world_ai": True}).status_code == 404


def test_a_full_shared_world_refuses_a_bot(env):
    call, _ = env
    world_id = _world(call, multiplayer=True, max_players=1)
    response = call("POST", f"/game/worlds/{world_id}/bots", who="host", json={"name": "Robo"})
    assert response.status_code == 409


def test_bot_limit(env):
    call, _ = env
    world_id = _world(call)
    for i in range(bots.MAX_BOTS_PER_WORLD):
        _bot(call, world_id, name=f"Bot {i}")
    assert call("POST", f"/game/worlds/{world_id}/bots", who="host", json={"name": "One more"}).status_code == 409


def test_bot_reads_its_own_state(env):
    call, _ = env
    world_id = _world(call)
    made = _bot(call, world_id)
    me = call("GET", "/game/bot/me", token=made["token"])
    assert me.status_code == 200, me.text
    body = me.json()
    assert body["world"]["id"] == world_id
    assert body["federation"]["id"] == made["bot"]["federation_id"]
    assert body["uses_world_ai"] is False
    assert body["you_cannot"]
    # A person has no bot view.
    assert call("GET", "/game/bot/me", who="host").status_code == 403
    # The bot can read its world like any player.
    assert call("GET", f"/game/worlds/{world_id}", token=made["token"]).status_code == 200


def test_bot_runs_its_own_promotion_only(env):
    call, sessions = env
    world_id = _world(call)
    made = _bot(call, world_id)
    token, fed = made["token"], made["bot"]["federation_id"]
    show = {"name": "Bot Night", "show_type": "weekly", "game_date": "2099-01-01"}
    mine = call("POST", f"/game/federations/{fed}/shows", token=token, json=show)
    assert mine.status_code in (200, 201), mine.text
    host_fed = _host_federation(sessions, world_id)
    assert call("POST", f"/game/federations/{host_fed}/shows", token=token, json=show).status_code == 403


@pytest.mark.parametrize("method,path", [
    ("POST", "/game/worlds/{w}/tick"),
    ("POST", "/game/worlds/{w}/advance"),
    ("PUT", "/game/worlds/{w}/llm-settings"),
    ("POST", "/game/new-game"),
    ("GET", "/game/worlds/{w}/bots"),
    ("POST", "/game/worlds/{w}/bots"),
    ("POST", "/game/worlds/{w}/invites"),
    ("GET", "/game/worlds/{w}/invites"),
    ("GET", "/game/auth/me"),
    ("GET", "/game/analytics/llm-usage"),
    ("POST", "/game/snapshots"),
    ("POST", "/game/snapshots/restore"),
])
def test_bot_is_refused_outside_its_seat(env, method, path):
    call, _ = env
    world_id = _world(call)
    token = _bot(call, world_id)["token"]
    response = call(method, path.format(w=world_id), token=token, json={})
    assert response.status_code == 403, (method, path, response.status_code, response.text)


def test_bot_read_denylist_blocks_global_llm_usage():
    assert bots.allowed("GET", "/game/analytics/llm-usage", "w1", "f1") is False
    assert bots.allowed("GET", "/game/analytics/llm-usage/", "w1", "f1") is False
    assert bots.allowed("GET", "/game/analytics/world/w1/summary", "w1", "f1") is True


def test_bad_tokens_are_refused(env):
    call, _ = env
    world_id = _world(call)
    _bot(call, world_id)
    assert call("GET", "/game/bot/me", token="lfb_nope").status_code == 401
    assert call("GET", "/game/bot/me", token="not-a-bot-token").status_code == 401


def test_rotating_a_token_retires_the_old_one(env):
    call, _ = env
    world_id = _world(call)
    made = _bot(call, world_id)
    rotated = call("POST", f"/game/worlds/{world_id}/bots/{made['bot']['id']}/token", who="host")
    assert rotated.status_code == 200
    assert call("GET", "/game/bot/me", token=made["token"]).status_code == 401
    assert call("GET", "/game/bot/me", token=rotated.json()["token"]).status_code == 200


def test_removing_a_bot_hands_its_promotion_back(env):
    call, sessions = env
    world_id = _world(call)
    made = _bot(call, world_id)
    assert call("DELETE", f"/game/worlds/{world_id}/bots/{made['bot']['id']}", who="host").status_code == 200
    assert call("GET", "/game/bot/me", token=made["token"]).status_code == 401
    with sessions() as db:
        assert db.get(GameFederationDB, made["bot"]["federation_id"]).is_npc is True
    assert call("POST", f"/game/worlds/{world_id}/bots/{made['bot']['id']}/token", who="host").status_code == 409


def test_bot_settings_toggle(env):
    call, _ = env
    world_id = _world(call)
    response = call("PUT", f"/game/worlds/{world_id}/bot-settings", who="host", json={"uses_world_ai": True})
    assert response.json() == {"uses_world_ai": True}
    assert call("GET", f"/game/worlds/{world_id}/bots", who="host").json()["uses_world_ai"] is True


def test_bot_request_leaves_no_mark_on_this_context(env):
    call, _ = env
    world_id = _world(call)
    assert call("GET", "/game/bot/me", token=_bot(call, world_id)["token"]).status_code == 200
    assert llm_policy._bot_request.get() is False


# ---------------------------------------------------------------------------
# The world's AI: a bot's moves use the rules unless the host allows otherwise
# ---------------------------------------------------------------------------

class _World:
    def __init__(self, bots_use_ai):
        config = {}
        llm_policy.set_settings(self, {"mode": "full"})
        config = dict(self.world_config)
        if bots_use_ai:
            config["bots_use_world_ai"] = True
        self.world_config = config
        self.id = "w-bots"

    world_config = None


def _allowed_as_bot(world, monkeypatch, wrap_as_world=False):
    monkeypatch.setattr(llm_policy, "_load_usage", lambda db, world_id: {})
    monkeypatch.setattr(llm_policy, "_count_ledgers", lambda db: None)

    def run():
        llm_policy.mark_bot_request()
        with llm_policy.world_scope(None, world):
            if wrap_as_world:
                with llm_policy.as_world():
                    return llm_policy.allowed("promo_judge")
            return llm_policy.allowed("promo_judge")

    return contextvars.copy_context().run(run)


def test_bot_moves_skip_the_world_ai_by_default(monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    assert _allowed_as_bot(_World(bots_use_ai=False), monkeypatch) is False
    assert _allowed_as_bot(_World(bots_use_ai=True), monkeypatch) is True


def test_the_day_advancing_is_the_worlds_even_in_a_bot_request(monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    assert _allowed_as_bot(_World(bots_use_ai=False), monkeypatch, wrap_as_world=True) is True


def test_people_are_unaffected(monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    monkeypatch.setattr(llm_policy, "_load_usage", lambda db, world_id: {})
    monkeypatch.setattr(llm_policy, "_count_ledgers", lambda db: None)
    with llm_policy.world_scope(None, _World(bots_use_ai=False)):
        assert llm_policy.allowed("promo_judge") is True


# ---------------------------------------------------------------------------
# What a token may do, path by path
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("method,path,ok", [
    ("GET", "/game/bot/me", True),
    ("GET", "/game/bot/moves", True),
    ("GET", "/game/worlds/W", True),
    ("GET", "/game/worlds/W/free-agents", True),
    ("GET", "/game/worlds/W/wrestlers", True),
    ("GET", "/game/worlds/W/promo-battles", True),
    ("GET", "/game/shows/S/card", True),
    ("GET", "/worlds/W/shows", True),
    ("GET", "/game/analytics/world/W/summary", True),
    ("GET", "/game/federations/F/roster", True),
    ("GET", "/game/worlds/OTHER", False),
    ("GET", "/game/worlds/OTHER/federations", False),
    ("GET", "/game/worlds/OTHER/wrestlers", False),
    ("GET", "/worlds/OTHER/shows", False),
    ("GET", "/game/analytics/world/OTHER/summary", False),
    ("GET", "/game/analytics/llm-usage", False),
    ("GET", "/game/federations/OTHER/roster", False),
    ("GET", "/game/federations/OTHER/shows", False),
    ("GET", "/game/worlds/W/bots", False),
    ("GET", "/game/worlds/W/invites", False),
    ("GET", "/game/worlds/W/spectators", False),
    ("GET", "/game/worlds/W/llm-settings", False),
    ("GET", "/game/worlds/W/llm-usage", False),
    ("GET", "/game/auth/me", False),
    ("GET", "/game/snapshots/S", False),
    ("GET", "/api/agents", False),
    ("HEAD", "/game/worlds/W", True),
    ("HEAD", "/game/worlds/OTHER", False),
    ("HEAD", "/game/analytics/llm-usage", False),
    ("POST", "/game/federations/F/shows", True),
    ("POST", "/game/federations/OTHER/shows", False),
    ("POST", "/game/shows/S/matches", True),
    ("POST", "/game/worlds/W/actions", True),
    ("POST", "/game/worlds/OTHER/actions", False),
    ("POST", "/game/worlds/W/promo-battles", True),
    ("POST", "/game/worlds/W/promo-battles/B/answer", True),
    ("POST", "/game/worlds/W/ready", True),
    ("DELETE", "/game/worlds/W/ready", True),
    ("POST", "/game/worlds/W/tick", False),
    ("PUT", "/game/worlds/W/llm-settings", False),
    ("POST", "/game/worlds/W/llm-test", False),
    ("POST", "/game/worlds/W/invites", False),
    ("DELETE", "/game/worlds/W", False),
    ("POST", "/game/new-game", False),
    # The moves added since bot seats arrived: a bot has what a person has.
    ("POST", "/game/federations/F/deals", True),
    ("POST", "/game/deals/D/accept", True),
    ("POST", "/game/deals/D/host", False),
    ("POST", "/game/incidents/I/respond", True),
    ("POST", "/game/federations/F/business/tv", True),
    ("POST", "/game/federations/OTHER/business/tv", False),
    ("POST", "/game/worlds/W/school", True),
    ("POST", "/game/worlds/OTHER/school", False),
    ("POST", "/game/worlds/W/brands", True),
    ("POST", "/game/shows/S/copy-last-card", True),
    ("PATCH", "/game/shows/S/segments/SEG", True),
    ("PATCH", "/worlds/W/federations/F/ppv-calendar/P", True),
    ("PATCH", "/worlds/W/federations/OTHER/ppv-calendar/P", False),
    ("PUT", "/game/worlds/W/league-clock", False),
    ("PUT", "/game/worlds/W/bot-settings", False),
    ("PUT", "/game/federations/F/commentary-team", True),
    ("PUT", "/game/federations/OTHER/commentary-team", False),
    ("PUT", "/game/wrestlers/WR/persona", True),
    ("PATCH", "/game/wrestlers/WR/career/memories/M", True),
])
def test_token_scope(method, path, ok):
    assert bots.allowed(method, path, "W", "F") is ok


def test_bot_cannot_read_other_worlds_foreign_entities_or_global_llm_usage(env):
    call, sessions = env
    world_a = _world(call)
    world_b = _world(call)
    made = _bot(call, world_a)
    bot_token = made["token"]
    fed_a = made["bot"]["federation_id"]

    # Create a show in world_a (by bot) and in world_b (by host) to test show card isolation.
    show_payload = {"name": "Card Night", "show_type": "weekly", "game_date": "2099-02-01"}
    show_a = call("POST", f"/game/federations/{fed_a}/shows", token=bot_token, json=show_payload)
    assert show_a.status_code in (200, 201), show_a.text
    show_a_id = show_a.json()["id"]

    fed_b = _host_federation(sessions, world_b)
    show_b = call("POST", f"/game/federations/{fed_b}/shows", who="host", json=show_payload)
    assert show_b.status_code in (200, 201), show_b.text
    show_b_id = show_b.json()["id"]

    wrestlers_a = call("GET", f"/game/worlds/{world_a}/wrestlers", token=bot_token)
    assert wrestlers_a.status_code == 200, wrestlers_a.text
    wrestler_a_id = wrestlers_a.json()[0]["id"]

    wrestlers_b = call("GET", f"/game/worlds/{world_b}/wrestlers", who="host")
    assert wrestlers_b.status_code == 200, wrestlers_b.text
    wrestler_b_id = wrestlers_b.json()[0]["id"]

    # Legitimate reads for the bot's own world and MCP flows succeed with 200.
    for path in [
        "/game/bot/me",
        f"/game/worlds/{world_a}",
        f"/game/worlds/{world_a}/federations",
        f"/game/worlds/{world_a}/wrestlers",
        f"/game/worlds/{world_a}/free-agents",
        f"/game/worlds/{world_a}/promo-battles",
        f"/game/analytics/world/{world_a}/summary",
        f"/worlds/{world_a}/shows",
        f"/game/shows/{show_a_id}/card",
        f"/game/wrestlers/{wrestler_a_id}",
        f"/game/federations/{fed_a}",
        f"/game/federations/{fed_a}/roster",
        f"/game/federations/{fed_a}/shows",
    ]:
        resp = call("GET", path, token=bot_token)
        assert resp.status_code == 200, (path, resp.status_code, resp.text)

    # Cross-world paths and server-wide endpoints are refused at the bot auth gate (403).
    for path in [
        f"/game/worlds/{world_b}",
        f"/game/worlds/{world_b}/federations",
        f"/game/worlds/{world_b}/wrestlers",
        f"/game/worlds/{world_b}/free-agents",
        f"/game/worlds/{world_b}/narrative",
        f"/game/worlds/{world_b}/news",
        f"/game/worlds/{world_b}/social",
        f"/game/analytics/world/{world_b}/summary",
        f"/worlds/{world_b}/shows",
        f"/worlds/{world_b}/ppv-calendar",
        "/game/analytics/llm-usage",
        f"/game/federations/{fed_b}",
        f"/game/federations/{fed_b}/roster",
        f"/game/federations/{fed_b}/shows",
    ]:
        resp = call("GET", path, token=bot_token)
        assert resp.status_code == 403, (path, resp.status_code, resp.text)

    # Foreign entity IDs without world_id in the URL are refused by route world-read guards (404).
    for path in [
        f"/game/shows/{show_b_id}/card",
        f"/game/wrestlers/{wrestler_b_id}",
        f"/game/wrestlers/{wrestler_b_id}/manager",
        f"/game/wrestlers/{wrestler_b_id}/stable",
    ]:
        resp = call("GET", path, token=bot_token)
        assert resp.status_code == 404, (path, resp.status_code, resp.text)

    # Non-member human players also get 404 on foreign world/entity reads, and 403 on global LLM usage.
    for path in [
        f"/game/worlds/{world_b}",
        f"/game/worlds/{world_b}/federations",
        f"/game/worlds/{world_b}/wrestlers",
        f"/game/analytics/world/{world_b}/summary",
        f"/worlds/{world_b}/shows",
        f"/game/federations/{fed_b}",
        f"/game/federations/{fed_b}/roster",
        f"/game/federations/{fed_b}/shows",
        f"/game/shows/{show_b_id}/card",
        f"/game/wrestlers/{wrestler_b_id}",
    ]:
        resp = call("GET", path, who="guest")
        assert resp.status_code == 404, (path, resp.status_code, resp.text)

    assert call("GET", "/game/analytics/llm-usage", who="host").status_code == 403
    with sessions.begin() as db:
        db.add(UserDB(id="admin", username="admin", email="admin@example.test", password_hash="unused", role="admin"))
    assert call("GET", "/game/analytics/llm-usage", who="admin").status_code == 200


def test_every_write_route_is_allowed_or_refused_on_purpose():
    """A new promoter move that nobody decided about would quietly leave agents behind."""
    undecided, both = [], []
    for path, ops in app.openapi()["paths"].items():
        filled = re.sub(r"\{[^}]+\}", "X", path.replace("{world_id}", "W").replace("{federation_id}", "F"))
        refused = any(re.fullmatch(pattern, path) for pattern in bots.REFUSED_MOVES.values())
        for method in ops:
            if method.upper() == "GET":
                continue
            ok = bots.allowed(method, filled, "W", "F")
            if not ok and not refused:
                undecided.append(f"{method.upper()} {path}")
            if ok and refused:
                both.append(f"{method.upper()} {path}")
    assert not undecided, f"Allow these for bot seats, or list them in REFUSED_MOVES: {undecided}"
    assert not both, f"Allowed and listed as refused: {both}"


def test_no_federation_means_no_writes():
    assert bots.allowed("POST", "/game/worlds/W/actions", "W", None) is False


# ---------------------------------------------------------------------------
# The connection kit (scripts/llmfed_mcp.py)
# ---------------------------------------------------------------------------

class _Response:
    def __init__(self, body):
        self._body = json.dumps(body).encode()

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def _kit(responses):
    seen = []

    def opener(req, timeout=None):
        seen.append(req)
        return _Response(responses.pop(0))

    return llmfed_mcp.Client("http://server", "lfb_test", opener=opener), seen


def test_kit_handshake_and_tool_list():
    client, _ = _kit([])
    init = llmfed_mcp.handle(client, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init["result"]["serverInfo"]["name"] == "llmfed"
    assert llmfed_mcp.handle(client, {"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    tools = llmfed_mcp.handle(client, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]
    names = {t["name"] for t in tools}
    assert {"get_state", "create_show", "book_match", "start_promo_battle", "mark_ready"} <= names
    assert all(t["inputSchema"]["type"] == "object" for t in tools)


def test_kit_calls_the_api_with_the_token():
    me = {"world": {"id": "W"}, "federation": {"id": "F"}}
    client, seen = _kit([me, {"id": "show-1"}])
    reply = llmfed_mcp.handle(client, {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {
        "name": "create_show", "arguments": {"name": "Bot Night", "game_date": "2099-01-01"}}})
    assert "show-1" in reply["result"]["content"][0]["text"]
    assert seen[0].get_header("X-bot-token") == "lfb_test"
    assert seen[1].full_url == "http://server/game/federations/F/shows"
    assert json.loads(seen[1].data)["show_type"] == "weekly"


def test_kit_reports_errors_as_tool_errors():
    client, _ = _kit([])

    def refuse(req, timeout=None):
        raise llmfed_mcp.ApiError("403: A bot seat can't do that")

    client._open = refuse
    reply = llmfed_mcp.handle(client, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                       "params": {"name": "get_state", "arguments": {}}})
    assert reply["result"]["isError"] is True
    unknown = llmfed_mcp.handle(client, {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                         "params": {"name": "nope"}})
    assert unknown["error"]["code"] == -32602
