"""Federation scoping and roster ownership tests for direct manager, stable, and storyline routes."""

import pytest
import pytest_asyncio
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.dependencies import (
    require_federation_write_access,
    require_wrestlers_in_federation,
)
from api_gateway.main import app
from api_gateway.security import TokenData, create_access_token
from game_service import bot_seat_service, manager_service
from models.db_models import Base
from models.game_models import (
    ContractDB,
    GameFederationDB,
    GameWrestlerDB,
    ManagerClientDB,
    ManagerDB,
    PlayerDB,
    StableDB,
    StableMemberDB,
    StorylineDB,
    StorylineParticipantDB,
    UserDB,
    WorldDB,
)


def _seed_shared_world(sessions):
    with sessions.begin() as db:
        db.add_all([
            WorldDB(id="w-shared", name="Shared World", is_multiplayer=True, max_players=4,
                    current_game_date="2026-02-01"),
            WorldDB(id="w-other", name="Other World", current_game_date="2026-02-01"),
            UserDB(id="host", username="host", email="host@example.test", password_hash="unused"),
            UserDB(id="guest", username="guest", email="guest@example.test", password_hash="unused"),
            UserDB(id="bot-user", username="bot-user", email="bot@example.test", password_hash="unused"),
            UserDB(id="wrestler-user", username="wrestler-user", email="w@example.test", password_hash="unused"),
            UserDB(id="admin", username="admin", email="admin@example.test", password_hash="unused", role="admin"),
        ])
        db.flush()
        db.add_all([
            GameFederationDB(id="host-fed", world_id="w-shared", name="Host Fed", is_npc=False),
            GameFederationDB(id="guest-fed", world_id="w-shared", name="Guest Fed", is_npc=False),
            GameFederationDB(id="bot-fed", world_id="w-shared", name="Bot Fed", is_npc=False),
            GameFederationDB(id="other-fed", world_id="w-other", name="Other Fed", is_npc=False),
        ])
        db.flush()
        db.add_all([
            GameWrestlerDB(id="host-w1", world_id="w-shared", name="Host One"),
            GameWrestlerDB(id="host-w2", world_id="w-shared", name="Host Two"),
            GameWrestlerDB(id="guest-w1", world_id="w-shared", name="Guest One"),
            GameWrestlerDB(id="guest-w2", world_id="w-shared", name="Guest Two"),
            GameWrestlerDB(id="guest-w3", world_id="w-shared", name="Guest Three"),
            GameWrestlerDB(id="bot-w1", world_id="w-shared", name="Bot One"),
            GameWrestlerDB(id="bot-w2", world_id="w-shared", name="Bot Two"),
            GameWrestlerDB(id="bot-w3", world_id="w-shared", name="Bot Three"),
            GameWrestlerDB(id="free-agent", world_id="w-shared", name="Free Agent"),
            GameWrestlerDB(id="other-w1", world_id="w-other", name="Other Wrestler"),
        ])
        db.flush()
        bot_player = PlayerDB(
            id="bot-player", user_id="bot-user", world_id="w-shared",
            player_type="promoter", federation_id="bot-fed",
        )
        db.add_all([
            PlayerDB(id="host-player", user_id="host", world_id="w-shared",
                     player_type="promoter", federation_id="host-fed"),
            PlayerDB(id="guest-player", user_id="guest", world_id="w-shared",
                     player_type="promoter", federation_id="guest-fed"),
            bot_player,
            PlayerDB(id="wrestler-player", user_id="wrestler-user", world_id="w-shared",
                     player_type="wrestler", wrestler_id="free-agent"),
            ContractDB(world_id="w-shared", federation_id="host-fed", wrestler_id="host-w1",
                       status="active", start_date="2026-01-01"),
            ContractDB(world_id="w-shared", federation_id="host-fed", wrestler_id="host-w2",
                       status="active", start_date="2026-01-01"),
            ContractDB(world_id="w-shared", federation_id="guest-fed", wrestler_id="guest-w1",
                       status="active", start_date="2026-01-01"),
            ContractDB(world_id="w-shared", federation_id="guest-fed", wrestler_id="guest-w2",
                       status="active", start_date="2026-01-01"),
            ContractDB(world_id="w-shared", federation_id="guest-fed", wrestler_id="guest-w3",
                       status="active", start_date="2026-01-01"),
            ContractDB(world_id="w-shared", federation_id="bot-fed", wrestler_id="bot-w1",
                       status="active", start_date="2026-01-01"),
            ContractDB(world_id="w-shared", federation_id="bot-fed", wrestler_id="bot-w2",
                       status="active", start_date="2026-01-01"),
            ContractDB(world_id="w-shared", federation_id="bot-fed", wrestler_id="bot-w3",
                       status="active", start_date="2026-01-01"),
            ManagerDB(id="host-mgr", world_id="w-shared", federation_id="host-fed", name="Host Manager"),
            ManagerDB(id="guest-mgr", world_id="w-shared", federation_id="guest-fed", name="Guest Manager"),
            ManagerDB(id="bot-mgr", world_id="w-shared", federation_id="bot-fed", name="Bot Manager"),
            ManagerDB(id="unscoped-mgr", world_id="w-shared", federation_id=None, name="Unscoped Manager"),
            StableDB(id="guest-stable", world_id="w-shared", federation_id="guest-fed", name="Guest Stable"),
            StableDB(id="bot-stable", world_id="w-shared", federation_id="bot-fed", name="Bot Stable"),
            StorylineDB(id="host-story", world_id="w-shared", federation_id="host-fed", name="Host Story"),
            StorylineDB(id="unscoped-host-story", world_id="w-shared", federation_id=None, name="Unscoped Host"),
            StorylineDB(id="unscoped-guest-story", world_id="w-shared", federation_id=None, name="Unscoped Guest"),
            StorylineDB(id="unscoped-empty-story", world_id="w-shared", federation_id=None, name="Unscoped Empty"),
        ])
        db.flush()
        db.add_all([
            StableMemberDB(stable_id="guest-stable", wrestler_id="guest-w1", role="leader"),
            StableMemberDB(stable_id="guest-stable", wrestler_id="guest-w2", role="member"),
            StableMemberDB(stable_id="bot-stable", wrestler_id="bot-w1", role="leader"),
            StableMemberDB(stable_id="bot-stable", wrestler_id="bot-w2", role="member"),
            ManagerClientDB(id="host-bond", world_id="w-shared", manager_id="host-mgr",
                            client_wrestler_id="host-w1"),
            ManagerClientDB(id="unscoped-bond", world_id="w-shared", manager_id="unscoped-mgr",
                            client_wrestler_id="host-w1"),
            ManagerClientDB(id="cross-fed-bond", world_id="w-shared", manager_id="guest-mgr",
                            client_wrestler_id="host-w2"),
            StorylineParticipantDB(storyline_id="unscoped-host-story", wrestler_id="host-w1", role="protagonist"),
            StorylineParticipantDB(storyline_id="unscoped-host-story", wrestler_id="host-w2", role="antagonist"),
            StorylineParticipantDB(storyline_id="unscoped-guest-story", wrestler_id="guest-w1", role="protagonist"),
            StorylineParticipantDB(storyline_id="unscoped-guest-story", wrestler_id="guest-w2", role="antagonist"),
        ])
        from models.game_models import BotSeatDB
        raw_token = f"{bot_seat_service.TOKEN_PREFIX}test-bot-token-for-scoping-0001"
        db.add(BotSeatDB(
            id="bot-seat-1",
            world_id="w-shared",
            player_id=bot_player.id,
            user_id="bot-user",
            name="Rival Bot",
            token_hash=bot_seat_service.hash_token(raw_token),
            token_hint="0001",
        ))
        return raw_token


@pytest_asyncio.fixture
async def shared_env(tmp_path, monkeypatch):
    db_path = tmp_path / "scoping.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine, autoflush=False)
    auth_sessions = async_sessionmaker(bind=auth_engine)
    Base.metadata.create_all(engine)
    bot_token = _seed_shared_world(sessions)

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with auth_sessions() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)

    def call(method, path, *, user=None, bot=False, **kwargs):
        headers = {}
        if bot:
            headers["X-Bot-Token"] = bot_token
        elif user:
            headers["Authorization"] = f"Bearer {create_access_token({'sub': user})}"
        return client.request(method, path, headers=headers, **kwargs)

    try:
        yield call, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


# ---------------------------------------------------------------------------
# Unit tests for dependencies and manager_service world scoping
# ---------------------------------------------------------------------------

def test_unit_require_federation_write_access_and_roster_guard(shared_env):
    _, sessions = shared_env
    guest = TokenData(user_id="guest", role="player")
    wrestler_user = TokenData(user_id="wrestler-user", role="player")
    admin = TokenData(user_id="admin", role="admin")

    with sessions() as db:
        # Promoter defaults to own federation when allow_default=True
        assert require_federation_write_access(db, guest, "w-shared", None, allow_default=True) == "guest-fed"
        # Non-admin rejected when allow_default=False and federation_id is None
        with pytest.raises(HTTPException) as exc:
            require_federation_write_access(db, guest, "w-shared", None, allow_default=False)
        assert exc.value.status_code == 403
        # Wrestler player cannot default to a federation
        with pytest.raises(HTTPException) as exc:
            require_federation_write_access(db, wrestler_user, "w-shared", None, allow_default=True)
        assert exc.value.status_code == 403
        # Admin override preserved for unscoped writes
        assert require_federation_write_access(db, admin, "w-shared", None, allow_default=False) is None

        # Same-federation wrestlers pass
        require_wrestlers_in_federation(db, guest, "w-shared", "guest-fed", ["guest-w1", "guest-w2"])
        # Rival-federation wrestler rejected with 403
        with pytest.raises(HTTPException) as exc:
            require_wrestlers_in_federation(db, guest, "w-shared", "guest-fed", ["guest-w1", "host-w1"])
        assert exc.value.status_code == 403
        # Free agent rejected for non-admin
        with pytest.raises(HTTPException) as exc:
            require_wrestlers_in_federation(db, guest, "w-shared", "guest-fed", ["free-agent"])
        assert exc.value.status_code == 403
        # Free agent allowed for admin
        require_wrestlers_in_federation(db, admin, "w-shared", "guest-fed", ["free-agent"])


def test_unit_generate_manager_promo_scopes_by_world_id(shared_env):
    _, sessions = shared_env
    with sessions() as db:
        # Valid same-world promo succeeds
        ok = manager_service.generate_manager_promo(
            db, "guest-mgr", "guest-w1", "host-w1", world_id="w-shared",
        )
        assert ok["content"]
        assert ok["target_name"] == "Host One"

        # Cross-world client returns empty content
        bad_client = manager_service.generate_manager_promo(
            db, "guest-mgr", "other-w1", world_id="w-shared",
        )
        assert bad_client["content"] == ""

        # Cross-world target is ignored when scoped by world_id
        bad_target = manager_service.generate_manager_promo(
            db, "guest-mgr", "guest-w1", "other-w1", world_id="w-shared",
        )
        assert bad_target["content"]
        assert bad_target["target_name"] is None


# ---------------------------------------------------------------------------
# Proof-script verification checks (human rival promoter & bot seat)
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("actor", ["guest", "bot"])
def test_proof_script_cross_federation_mutations_return_403(shared_env, actor):
    call, sessions = shared_env
    auth = {"bot": True} if actor == "bot" else {"user": "guest"}
    own_fed = "bot-fed" if actor == "bot" else "guest-fed"
    own_w1 = "bot-w1" if actor == "bot" else "guest-w1"
    own_mgr = "bot-mgr" if actor == "bot" else "guest-mgr"
    own_stable = "bot-stable" if actor == "bot" else "guest-stable"

    # 1. Assign unscoped or own-scoped manager to host_w1 -> 403
    for mgr_id in ("unscoped-mgr", own_mgr):
        r = call("POST", "/game/worlds/w-shared/manager-bonds",
                 json={"manager_id": mgr_id, "client_wrestler_id": "host-w1"}, **auth)
        assert r.status_code == 403, f"mgr={mgr_id}: {r.status_code} {r.text}"

    # 2. Form stable with host_w1 as founding member -> 403
    r = call("POST", "/game/worlds/w-shared/stables", json={
        "name": "Canary", "leader_id": own_w1, "founding_member_ids": [own_w1, "host-w1"],
    }, **auth)
    assert r.status_code == 403, r.text

    # 3. Add host_w2 to own stable -> 403
    r = call("POST", f"/game/stables/{own_stable}/members",
             json={"wrestler_id": "host-w2", "role": "recruit"}, **auth)
    assert r.status_code == 403, r.text

    # 4. Create storyline referencing host_w1 -> 403
    r = call("POST", "/game/worlds/w-shared/storylines", json={
        "federation_id": own_fed, "wrestler_ids": [own_w1, "host-w1"], "storyline_type": "feud",
    }, **auth)
    assert r.status_code == 403, r.text

    # 5. Resolve host unscoped storyline -> 403
    r = call("PATCH", "/game/storylines/unscoped-host-story",
             json={"status": "resolved", "heat_boost": -20}, **auth)
    assert r.status_code == 403, r.text

    # Verify DB state unchanged
    with sessions() as db:
        assert db.query(StableDB).filter_by(name="Canary").count() == 0
        assert db.query(StableMemberDB).filter_by(stable_id=own_stable, wrestler_id="host-w2").count() == 0
        assert db.get(StorylineDB, "unscoped-host-story").status == "active"


# ---------------------------------------------------------------------------
# All 8 routes: allowed same-federation vs denied cross-federation / unscoped
# ---------------------------------------------------------------------------

def test_all_eight_routes_same_fed_allowed_and_cross_fed_denied(shared_env):
    call, sessions = shared_env

    # 1. api_create_manager
    # Guest omitting federation_id defaults to guest-fed (never unscoped)
    r = call("POST", "/game/worlds/w-shared/managers", json={"name": "Guest Default Mgr"}, user="guest")
    assert r.status_code == 201, r.text
    assert r.json()["federation_id"] == "guest-fed"
    # Guest targeting host-fed -> 403
    r = call("POST", "/game/worlds/w-shared/managers", params={"federation_id": "host-fed"},
             json={"name": "Poached Mgr"}, user="guest")
    assert r.status_code == 403, r.text
    # Wrestler player cannot create unscoped manager -> 403
    r = call("POST", "/game/worlds/w-shared/managers", json={"name": "Wrestler Mgr"}, user="wrestler-user")
    assert r.status_code == 403, r.text
    # Admin can still create unscoped manager -> 201
    r = call("POST", "/game/worlds/w-shared/managers", json={"name": "Admin Freelance"}, user="admin")
    assert r.status_code == 201, r.text
    assert r.json()["federation_id"] is None

    # 2. api_assign_manager
    # Guest assigns own manager to own wrestler -> 201
    r = call("POST", "/game/worlds/w-shared/manager-bonds",
             json={"manager_id": "guest-mgr", "client_wrestler_id": "guest-w1"}, user="guest")
    assert r.status_code == 201, r.text
    guest_bond_id = r.json()["id"]
    # Guest assigns own manager to free agent -> 403
    r = call("POST", "/game/worlds/w-shared/manager-bonds",
             json={"manager_id": "guest-mgr", "client_wrestler_id": "free-agent"}, user="guest")
    assert r.status_code == 403, r.text

    # 3. api_remove_manager_bond
    # Guest cannot remove host bond, unscoped bond, or legacy cross-fed bond -> 403
    for bid in ("host-bond", "unscoped-bond", "cross-fed-bond"):
        r = call("DELETE", f"/game/manager-bonds/{bid}", user="guest")
        assert r.status_code == 403, f"bond={bid}: {r.status_code} {r.text}"
    # Bot cannot remove host bond -> 403
    r = call("DELETE", "/game/manager-bonds/host-bond", bot=True)
    assert r.status_code == 403, r.text
    # Guest removes own valid bond -> 204
    r = call("DELETE", f"/game/manager-bonds/{guest_bond_id}", user="guest")
    assert r.status_code == 204, r.text

    # 4. api_manager_promo
    # Guest cuts promo for own client targeting host wrestler in same world -> 200
    r = call("POST", "/game/managers/guest-mgr/promo",
             params={"client_wrestler_id": "guest-w1", "target_wrestler_id": "host-w1"}, user="guest")
    assert r.status_code == 200, r.text
    assert r.json()["content"]
    # Guest cuts promo with foreign client -> 403
    r = call("POST", "/game/managers/guest-mgr/promo",
             params={"client_wrestler_id": "host-w1"}, user="guest")
    assert r.status_code == 403, r.text
    # Guest cuts promo with unscoped manager -> 403
    r = call("POST", "/game/managers/unscoped-mgr/promo",
             params={"client_wrestler_id": "guest-w1"}, user="guest")
    assert r.status_code == 403, r.text
    # Guest cuts promo targeting wrestler from another world -> 404
    r = call("POST", "/game/managers/guest-mgr/promo",
             params={"client_wrestler_id": "guest-w1", "target_wrestler_id": "other-w1"}, user="guest")
    assert r.status_code == 404, r.text

    # 5. api_create_stable
    # Guest creates stable with own wrestlers & own manager -> 201
    r = call("POST", "/game/worlds/w-shared/stables", json={
        "name": "Guest Squad", "leader_id": "guest-w1",
        "founding_member_ids": ["guest-w1", "guest-w2"], "manager_id": "guest-mgr",
    }, user="guest")
    assert r.status_code == 201, r.text
    # Guest creates stable with host manager or unscoped manager -> 403
    for bad_mgr in ("host-mgr", "unscoped-mgr"):
        r = call("POST", "/game/worlds/w-shared/stables", json={
            "name": "Bad Mgr Stable", "leader_id": "guest-w1",
            "founding_member_ids": ["guest-w1", "guest-w2"], "manager_id": bad_mgr,
        }, user="guest")
        assert r.status_code == 403, f"mgr={bad_mgr}: {r.status_code} {r.text}"
    # Guest creates stable with free agent -> 403
    r = call("POST", "/game/worlds/w-shared/stables", json={
        "name": "Free Agent Stable", "leader_id": "guest-w1",
        "founding_member_ids": ["guest-w1", "free-agent"],
    }, user="guest")
    assert r.status_code == 403, r.text

    # 6. api_add_stable_member
    # Guest adds own wrestler to own stable -> 201
    r = call("POST", "/game/stables/guest-stable/members",
             json={"wrestler_id": "guest-w3", "role": "enforcer"}, user="guest")
    assert r.status_code == 201, r.text
    # Guest adds free agent -> 403
    r = call("POST", "/game/stables/guest-stable/members",
             json={"wrestler_id": "free-agent", "role": "recruit"}, user="guest")
    assert r.status_code == 403, r.text

    # 7. api_create_storyline
    # Guest creates storyline with own wrestlers (federation_id omitted -> defaults to guest-fed) -> 201
    r = call("POST", "/game/worlds/w-shared/storylines", json={
        "wrestler_ids": ["guest-w1", "guest-w2"], "storyline_type": "feud", "name": "Guest Feud",
    }, user="guest")
    assert r.status_code == 201, r.text
    assert r.json()["federation_id"] == "guest-fed"
    guest_story_id = r.json()["id"]
    # Guest omits federation_id with free agent + host wrestler -> 403
    r = call("POST", "/game/worlds/w-shared/storylines", json={
        "wrestler_ids": ["free-agent", "host-w1"], "storyline_type": "feud",
    }, user="guest")
    assert r.status_code == 403, r.text

    # 8. api_advance_storyline
    # Guest advances own scoped storyline -> 200
    r = call("PATCH", f"/game/storylines/{guest_story_id}", json={"status": "active", "heat_boost": 10}, user="guest")
    assert r.status_code == 200, r.text
    # Guest advances host scoped storyline -> 403
    r = call("PATCH", "/game/storylines/host-story", json={"status": "resolved"}, user="guest")
    assert r.status_code == 403, r.text
    # Guest advances unscoped storyline with NO participants -> 403
    r = call("PATCH", "/game/storylines/unscoped-empty-story", json={"status": "resolved"}, user="guest")
    assert r.status_code == 403, r.text
    # Guest advances unscoped storyline where ALL participants belong to guest-fed -> 200
    r = call("PATCH", "/game/storylines/unscoped-guest-story", json={"status": "active"}, user="guest")
    assert r.status_code == 200, r.text
    # Admin can advance unscoped empty storyline -> 200
    r = call("PATCH", "/game/storylines/unscoped-empty-story", json={"status": "active"}, user="admin")
    assert r.status_code == 200, r.text
