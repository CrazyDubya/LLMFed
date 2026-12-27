"""Bot seats over the web: the /mcp endpoint, the web sign-in, and the tools for playing over many days."""

import hashlib
import html
import json
import re
from base64 import urlsafe_b64encode
from urllib.parse import parse_qs, urlsplit

import pytest

from api_gateway.main import app
from api_gateway.routes import mcp_routes
from game_service import bot_seat_service as bots
from scripts import llmfed_mcp
from tests.test_bot_seats import _bot, _world, env  # noqa: F401

CALLBACK = "https://chat.example.com/callback?app=1"
VERIFIER = "a-long-enough-verifier-for-this-test-0123456789"
CHALLENGE = urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()


@pytest.fixture
def seat(env):  # noqa: F811
    call, _ = env
    world_id = _world(call, multiplayer=True, max_players=3)
    return call, world_id, _bot(call, world_id)["token"]


def _rpc(call, token, method, params=None, **kw):
    return call("POST", "/mcp", token=token, json={"jsonrpc": "2.0", "id": 1, "method": method,
                                                   **({"params": params} if params else {})}, **kw)


def _tool(call, token, name, **arguments):
    reply = _rpc(call, token, "tools/call", {"name": name, "arguments": arguments})
    assert reply.status_code == 200, reply.text
    result = reply.json()["result"]
    text = result["content"][0]["text"]
    assert not result.get("isError"), text
    return json.loads(text)


# -- the endpoint --------------------------------------------------------------------------

def test_an_agent_plays_a_turn_over_the_web(seat):
    call, world_id, token = seat
    hello = _rpc(call, token, "initialize", {"protocolVersion": "2025-11-25"}).json()["result"]
    assert hello["protocolVersion"] == "2025-11-25"
    assert "mark_ready" in hello["instructions"]
    assert call("POST", "/mcp", token=token,
                json={"jsonrpc": "2.0", "method": "notifications/initialized"}).status_code == 202
    tools = {t["name"]: t for t in _rpc(call, token, "tools/list").json()["result"]["tools"]}
    assert {"get_state", "book_week", "wait_for_turn", "save_notes", "list_moves"} <= set(tools)
    assert tools["get_state"]["annotations"]["readOnlyHint"] is True
    assert tools["mark_ready"]["annotations"]["readOnlyHint"] is False

    state = _tool(call, token, "get_state")
    assert state["world"]["id"] == world_id
    assert state["needs_you"] == {"items": [], "more": 0}
    # Four who can all face each other, so there's always a match to book.
    agents = [a for a in _tool(call, token, "list_free_agents") if not a["is_injured"]]
    men, women = ([a for a in agents if a["gender"] == g] for g in ("male", "female"))
    for agent in max(men, women, key=len)[:4]:
        _tool(call, token, "sign_free_agent", wrestler_id=agent["id"], salary_weekly=agent["asking_price"])
    assert call("PUT", f"/game/worlds/{world_id}/turn", who="host", json={"tick_mode": "ready"}).status_code == 200
    _tool(call, token, "mark_ready", days=2)
    assert _tool(call, token, "wait_for_turn", seconds=0)["moved"] is False
    assert call("POST", f"/game/worlds/{world_id}/ready", who="host", json={"days": 2}).status_code == 200
    moved = _tool(call, token, "wait_for_turn", since_tick=state["world"]["tick"], seconds=0)
    assert moved["moved"] is True

    assert len(_tool(call, token, "get_state")["roster"]) >= 2
    first = _tool(call, token, "book_week")["shows"]
    assert len(first) == 1 and first[0]["card"], first
    again = _tool(call, token, "book_week")["shows"]
    assert again[0]["show"]["id"] == first[0]["show"]["id"]
    assert "left as it was" in again[0]["result"]


def test_a_show_that_went_by_empty_does_not_block_the_next_week(seat):
    call, world_id, token = seat
    empty = _tool(call, token, "book_week")["shows"][0]
    assert "sign wrestlers first" in empty["result"]
    assert call("POST", f"/game/worlds/{world_id}/tick", who="host", params={"days": 7}).status_code == 200
    assert _tool(call, token, "get_state")["upcoming_shows"] == []
    assert _tool(call, token, "book_week")["shows"][0]["show"]["id"] != empty["show"]["id"]


def test_a_refused_move_comes_back_as_words(seat):
    call, world_id, token = seat
    reply = _rpc(call, token, "tools/call", {"name": "api_request", "arguments": {
        "method": "POST", "path": f"/game/worlds/{world_id}/tick"}}).json()["result"]
    assert reply["isError"] is True
    assert "403" in reply["content"][0]["text"] and "bot seat" in reply["content"][0]["text"]


def test_without_a_good_token_it_points_at_the_sign_in(seat):
    call, world_id, token = seat
    for bad in (None, "lfb_wrong", "nonsense"):
        reply = _rpc(call, bad, "tools/list")
        assert reply.status_code == 401
        assert 'resource_metadata="http://localhost/.well-known/oauth-protected-resource/mcp"' \
            in reply.headers["www-authenticate"]
    bot_id = call("GET", f"/game/worlds/{world_id}/bots", who="host").json()["bots"][0]["id"]
    call("DELETE", f"/game/worlds/{world_id}/bots/{bot_id}", who="host")
    assert _rpc(call, token, "tools/list").status_code == 401


def test_a_persons_sign_in_is_not_a_seat(seat):
    call, _, _ = seat
    reply = call("POST", "/mcp", who="host", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert reply.status_code == 401


def test_other_methods_and_bad_messages(seat):
    call, _, token = seat
    assert call("GET", "/mcp", token=token).status_code == 405
    assert call("POST", "/mcp", token=token, content=b"{").status_code == 400
    assert call("POST", "/mcp", token=token, json=[]).status_code == 400


# -- notes and moves -----------------------------------------------------------------------

def test_notes_come_back_and_stay_private(seat):
    call, world_id, token = seat
    _tool(call, token, "save_notes", notes="Push Ivy to the title by June.")
    _tool(call, token, "save_notes", notes="Ivy is champion. Next: Rook.")
    assert _tool(call, token, "get_state")["your_notes"] == "Ivy is champion. Next: Rook."
    other = _bot(call, world_id, name="Other")["token"]
    assert _tool(call, other, "get_state")["your_notes"] == ""
    assert call("PUT", "/game/bot/notes", who="host", json={"notes": "x"}).status_code == 403
    assert call("PUT", "/game/bot/notes", token=token, json={"notes": "x" * (bots.NOTES_MAX + 1)}).status_code == 422
    # A new token keeps the seat's notes.
    bot_id = next(b["id"] for b in call("GET", f"/game/worlds/{world_id}/bots", who="host").json()["bots"]
                  if b["name"] == "Robo")
    fresh = call("POST", f"/game/worlds/{world_id}/bots/{bot_id}/token", who="host").json()["token"]
    assert _tool(call, fresh, "get_state")["your_notes"].startswith("Ivy is champion")


def test_moves_are_the_ones_the_seat_may_make(seat):
    call, world_id, token = seat
    state = _tool(call, token, "get_state")
    fed_id = state["federation"]["id"]
    moves = _tool(call, token, "list_moves")["moves"]
    assert len(moves) > 60
    assert all(m["method"] != "GET" for m in moves)
    assert all(bots.allowed(m["method"], re.sub(r"\{[^}]+\}", "X", m["path"]), world_id, fed_id) for m in moves)
    deals = _tool(call, token, "list_moves", search="deals")["moves"]
    assert any(m["path"] == f"/game/federations/{fed_id}/deals" and "body" in m for m in deals)
    assert len(deals) < len(moves)
    reads = _tool(call, token, "list_moves", search="renewal", reads=True)["moves"]
    assert reads and all(m["method"] == "GET" for m in reads)


# -- waiting -------------------------------------------------------------------------------

def test_waiting_stops_when_the_day_moves_or_time_runs_out():
    ticks = iter([5, 5, 6])

    class Fake:
        def me(self, refresh=False):
            return {"world": {"tick": next(ticks)}, "turn": None, "needs_you": None}

    slept = []
    moved = llmfed_mcp.wait_for_turn(Fake(), {"seconds": 45}, pause=slept.append)
    assert moved["moved"] is True and slept == [5, 5]

    class Still:
        def me(self, refresh=False):
            return {"world": {"tick": 5}, "turn": None}

    slept.clear()
    assert llmfed_mcp.wait_for_turn(Still(), {"seconds": 9999}, pause=slept.append)["moved"] is False
    assert sum(slept) == llmfed_mcp.MAX_WAIT_SECONDS


# -- signing in from the web ---------------------------------------------------------------

def _register(call, uris=(CALLBACK,), name="ChatGPT"):
    return call("POST", "/oauth/register", json={"client_name": name, "redirect_uris": list(uris)})


def _ask(client_id, /, **changes):
    return {"client_id": client_id, "redirect_uri": CALLBACK, "response_type": "code", "code_challenge": CHALLENGE,
            "code_challenge_method": "S256", "state": "s&1", **changes}


def _connect(call, token, client_id):
    sent = call("POST", "/oauth/authorize", data={**_ask(client_id), "seat_token": f" {token} "},
                follow_redirects=False)
    assert sent.status_code == 303, sent.text
    query = parse_qs(urlsplit(sent.headers["location"]).query)
    assert sent.headers["location"].startswith("https://chat.example.com/callback?")
    assert query["app"] == ["1"] and query["state"] == ["s&1"]
    return query["code"][0]


def _swap(call, client_id, code, /, **changes):
    return call("POST", "/oauth/token", data={
        "grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK, "client_id": client_id,
        "code_verifier": VERIFIER, **changes})


def test_a_web_client_signs_in_and_plays(seat):
    call, world_id, token = seat
    resource = call("GET", "/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == "http://localhost/mcp"
    server = call("GET", "/.well-known/oauth-authorization-server").json()
    assert server["issuer"] == resource["authorization_servers"][0]
    assert server["code_challenge_methods_supported"] == ["S256"]

    client_id = _register(call, name="<b>ChatGPT</b>").json()["client_id"]
    page = call("GET", "/oauth/authorize", params=_ask(client_id))
    assert page.status_code == 200
    assert html.escape("<b>ChatGPT</b>") in page.text and "<b>ChatGPT</b>" not in page.text
    assert "chat.example.com" in page.text
    assert page.headers["content-security-policy"].startswith("default-src 'none'")

    code = _connect(call, token, client_id)
    given = _swap(call, client_id, code)
    assert given.status_code == 200 and given.headers["cache-control"] == "no-store"
    access = given.json()["access_token"]
    assert _bearer(access)["result"]["tools"]
    # The code only works once.
    assert _swap(call, client_id, code).json() == {"error": "invalid_grant"}


def _bearer(access):
    from fastapi.testclient import TestClient
    reply = TestClient(app, base_url="http://localhost").post(
        "/mcp", headers={"Authorization": f"Bearer {access}"}, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert reply.status_code == 200, reply.text
    return reply.json()


@pytest.mark.parametrize("changes", [
    {"code_verifier": "someone-else"}, {"redirect_uri": "https://evil.example/"}, {"client_id": "other"},
])
def test_a_stolen_code_is_no_use(seat, changes):
    call, _, token = seat
    client_id = _register(call).json()["client_id"]
    code = _connect(call, token, client_id)
    assert _swap(call, client_id, code, **changes).status_code == 400
    assert _swap(call, client_id, code).status_code == 400, "a failed try uses the code up"


def test_an_old_code_is_refused(seat, monkeypatch):
    call, _, token = seat
    client_id = _register(call).json()["client_id"]
    code = _connect(call, token, client_id)
    now = mcp_routes.time.monotonic()
    monkeypatch.setattr(mcp_routes.time, "monotonic", lambda: now + mcp_routes.CODE_SECONDS + 5)
    assert _swap(call, client_id, code).status_code == 400


def test_a_wrong_token_goes_nowhere(seat):
    call, _, _ = seat
    client_id = _register(call).json()["client_id"]
    reply = call("POST", "/oauth/authorize", data={**_ask(client_id), "seat_token": "lfb_wrong"},
                 follow_redirects=False)
    assert reply.status_code == 400
    assert "isn&#x27;t a seat" in reply.text and "lfb_wrong" not in reply.text


@pytest.mark.parametrize("changes", [
    {"redirect_uri": "https://evil.example/callback"}, {"client_id": "made-up"},
    {"code_challenge_method": "plain"}, {"code_challenge": ""}, {"response_type": "token"},
])
def test_nobody_is_sent_somewhere_the_app_did_not_register(seat, changes):
    call, _, token = seat
    ask = _ask(_register(call).json()["client_id"], **changes)
    assert call("GET", "/oauth/authorize", params=ask).status_code == 400
    assert call("POST", "/oauth/authorize", data={**ask, "seat_token": token},
                follow_redirects=False).status_code == 400


@pytest.mark.parametrize("uri", ["http://evil.example/", "javascript:alert(1)", "https://", "https://a@b.example/",
                                 "https://a.example/#x", 7])
def test_only_safe_addresses_can_be_registered(seat, uri):
    call, _, _ = seat
    assert _register(call, uris=[uri]).status_code == 400
    assert _register(call, uris=[]).status_code == 400


def test_a_program_on_the_persons_computer_may_pick_its_port():
    assert mcp_routes._same_redirect("http://localhost:4312/callback", "http://localhost/callback")
    assert not mcp_routes._same_redirect("http://localhost:4312/other", "http://localhost/callback")
    assert not mcp_routes._same_redirect("https://a.example:444/cb", "https://a.example/cb")


def test_a_client_id_is_not_a_sign_in(seat):
    """Client ids are signed with the server's key; they mustn't pass for a person's token."""
    from fastapi.testclient import TestClient
    call, _, _ = seat
    client_id = _register(call).json()["client_id"]
    reply = TestClient(app, base_url="http://localhost").get(
        "/game/auth/me", headers={"Authorization": f"Bearer {client_id}"})
    assert reply.status_code == 401
