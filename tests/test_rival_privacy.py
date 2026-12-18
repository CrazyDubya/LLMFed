"""In a shared world, a rival promoter can't read another promotion's private plans."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from unittest.mock import AsyncMock

from agent_service.database import get_db_sync
from api_gateway import websocket_hub
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service.tick_feed import events_for
from game_service.world_ticker import WorldTicker
from models.core_models import PlayerDB, UserDB
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerActionDB, ShowDB

HOST, GUEST, ADMIN, OUTSIDER = "host", "guest", "admin", "outsider"


@pytest.fixture
def world(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False)
    with sessions.begin() as db:
        for uid in (HOST, GUEST, ADMIN, OUTSIDER):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    def get_db():
        with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(
        user_id=who["id"], role="admin" if who["id"] == ADMIN else "user",
    ))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client

            response = as_user(HOST).post("/game/new-game", json={
                "world": {"name": "Rivals", "is_multiplayer": True, "max_players": 2, "world_config": {"seed": 3}},
                "player": {"player_type": "promoter", "federation_name": "Host Wrestling"},
            })
            assert response.status_code == 201, response.text
            world_id = response.json()["world_id"]
            code = as_user(HOST).post(f"/game/worlds/{world_id}/invites", json={}).json()["code"]
            response = as_user(GUEST).post("/game/players", json={
                "world_id": world_id, "player_type": "promoter", "federation_name": "Guest Wrestling",
                "invite_code": code,
            })
            assert response.status_code == 201, response.text
            outsider_world = as_user(OUTSIDER).post("/game/new-game", json={
                "world": {"name": "Other World", "world_config": {"seed": 7}},
                "player": {"player_type": "promoter", "federation_name": "Outsider Wrestling"},
            })
            assert outsider_world.status_code == 201, outsider_world.text
            with sessions() as db:
                feds = {p.user_id: p.federation_id for p in db.query(PlayerDB).filter_by(world_id=world_id)}
                feds["npc"] = db.query(GameFederationDB.id).filter_by(world_id=world_id, is_npc=True).first()[0]
            yield as_user, sessions, world_id, feds
    finally:
        engine.dispose()


def _private_reads(world_id, fed_id):
    return [
        f"/game/federations/{fed_id}/scouting-shortlist",
        f"/game/worlds/{world_id}/federations/{fed_id}/audience",
        f"/game/worlds/{world_id}/federations/{fed_id}/audience/current",
        f"/game/analytics/world/{world_id}/federation/{fed_id}",
        f"/game/federations/{fed_id}/vision",
        f"/game/federations/{fed_id}/intents",
        f"/game/worlds/{world_id}/federations/{fed_id}/talent-offers",
        f"/game/federations/{fed_id}/show-presets",
    ]


def test_a_rival_cant_read_another_promotions_private_plans(world):
    as_user, sessions, world_id, feds = world
    for path in _private_reads(world_id, feds[HOST]):
        assert as_user(GUEST).get(path).status_code in (403, 404), path
        assert as_user(HOST).get(path).status_code == 200, path
    for path in _private_reads(world_id, feds[HOST])[:4]:
        assert as_user(ADMIN).get(path).status_code == 200, path


def test_an_ai_run_promotion_stays_readable_to_every_player(world):
    as_user, sessions, world_id, feds = world
    for path in _private_reads(world_id, feds["npc"])[:4]:
        assert as_user(GUEST).get(path).status_code == 200, path
        assert as_user(HOST).get(path).status_code == 200, path


def test_a_rivals_money_is_left_out(world):
    as_user, sessions, world_id, feds = world
    listing = {f["id"]: f for f in as_user(GUEST).get(f"/game/worlds/{world_id}/federations").json()}
    assert listing[feds[HOST]]["budget"] is None
    assert listing[feds[HOST]]["weekly_revenue"] is None
    assert listing[feds[GUEST]]["budget"] is not None
    assert listing[feds["npc"]]["budget"] is not None
    assert as_user(GUEST).get(f"/game/federations/{feds[HOST]}").json()["budget"] is None
    assert as_user(HOST).get(f"/game/federations/{feds[HOST]}").json()["budget"] is not None
    # The name, roster and public identity stay visible.
    assert as_user(GUEST).get(f"/game/federations/{feds[HOST]}").json()["name"] == "Host Wrestling"
    assert as_user(GUEST).get(f"/game/federations/{feds[HOST]}/roster").status_code == 200
    assert as_user(GUEST).get(f"/game/federations/{feds[HOST]}/identity").status_code == 200


def _queue_guest_signing(sessions, world_id, feds):
    with sessions.begin() as db:
        signed = {c.wrestler_id for c in db.query(ContractDB).filter_by(world_id=world_id, status="active")}
        wrestler = next(w for w in db.query(GameWrestlerDB).filter_by(world_id=world_id) if w.id not in signed)
        guest = db.query(PlayerDB).filter_by(world_id=world_id, user_id=GUEST).one()
        db.add(PlayerActionDB(
            world_id=world_id, player_id=guest.id, action_type="sign_wrestler",
            action_data={"wrestler_id": wrestler.id, "federation_id": feds[GUEST], "salary_weekly": 1500},
        ))


def test_the_live_feed_keeps_a_rivals_own_moves_to_them(world):
    as_user, sessions, world_id, feds = world
    _queue_guest_signing(sessions, world_id, feds)
    with sessions() as db:
        day = WorldTicker(db, world_id).tick(1)["day_results"][-1]
        db.commit()

    line = "Processed action: sign_wrestler"
    assert line not in day["events"]
    assert line not in events_for(day, HOST)
    assert line in events_for(day, GUEST)
    assert line in events_for(day, HOST, is_admin=True)
    public = events_for(day, HOST)
    assert public == day["events"]
    assert [e for e in events_for(day, GUEST) if e != line] == public  # same public lines, same order

    response = as_user(HOST).post(f"/game/worlds/{world_id}/tick")
    assert response.status_code == 200
    assert not any(e.startswith("Processed action") for e in response.json()["events_today"])


@pytest.mark.asyncio
async def test_each_socket_gets_only_its_own_players_lines(world):
    as_user, sessions, world_id, feds = world
    host_socket, guest_socket = AsyncMock(), AsyncMock()
    manager = websocket_hub.ConnectionManager()
    for socket, user in ((host_socket, HOST), (guest_socket, GUEST)):
        await manager.connect(socket, world_id, user_id=user)
    day = {"events": ["Show completed: Nitro"], "feed": [
        {"text": "Show completed: Nitro", "to": None},
        {"text": "Processed action: book_show", "to": [GUEST]},
    ]}
    real_manager = websocket_hub.manager
    websocket_hub.manager = manager
    try:
        await websocket_hub.publish_tick(world_id, {
            "new_game_date": "2026-01-02", "new_tick": 1, "day_results": [day],
        }, auto=False)
    finally:
        websocket_hub.manager = real_manager

    def tick_events(socket):
        return next(c.args[0]["events"] for c in socket.send_json.await_args_list if c.args[0]["type"] == "tick")

    assert tick_events(host_socket) == ["Show completed: Nitro"]
    assert tick_events(guest_socket) == ["Show completed: Nitro", "Processed action: book_show"]


def _seed_financial_shows(sessions, world_id, feds):
    with sessions.begin() as db:
        host_show = ShowDB(
            world_id=world_id,
            federation_id=feds[HOST],
            name="Host Bash",
            show_type="ppv",
            venue="Host Arena",
            venue_cost=12345.0,
            capacity=5000,
            attendance=4200,
            game_date="2026-01-10",
            is_completed=True,
            overall_rating=84.5,
            tv_rating=2.4,
            gate_revenue=67890.0,
            ppv_buys=4321,
        )
        guest_show = ShowDB(
            world_id=world_id,
            federation_id=feds[GUEST],
            name="Guest Night",
            show_type="weekly",
            venue="Guest Hall",
            venue_cost=5500.0,
            capacity=3000,
            attendance=2100,
            game_date="2026-01-11",
            is_completed=True,
            overall_rating=76.0,
            tv_rating=1.8,
            gate_revenue=21000.0,
            ppv_buys=1200,
        )
        npc_show = ShowDB(
            world_id=world_id,
            federation_id=feds["npc"],
            name="AI Supercard",
            show_type="ppv",
            venue="AI Dome",
            venue_cost=8000.0,
            capacity=4500,
            attendance=3500,
            game_date="2026-01-12",
            is_completed=True,
            overall_rating=81.0,
            tv_rating=2.1,
            gate_revenue=33000.0,
            ppv_buys=2500,
        )
        db.add_all([host_show, guest_show, npc_show])
        db.flush()
        return {"host": host_show.id, "guest": guest_show.id, "npc": npc_show.id}


def test_show_finances_are_redacted_for_rivals_and_outsiders(world):
    as_user, sessions, world_id, feds = world
    show_ids = _seed_financial_shows(sessions, world_id, feds)

    def world_shows_by_id(user_id, *, include_counts=False):
        resp = as_user(user_id).get(f"/worlds/{world_id}/shows", params={"include_counts": include_counts})
        assert resp.status_code == 200, resp.text
        rows = resp.json()["shows"] if include_counts else resp.json()
        return {row["id"]: row for row in rows}

    def fed_shows_by_id(user_id, fed_id):
        resp = as_user(user_id).get(f"/game/federations/{fed_id}/shows")
        assert resp.status_code == 200, resp.text
        return {row["id"]: row for row in resp.json()}

    def show_card(user_id, show_id):
        resp = as_user(user_id).get(f"/game/shows/{show_id}/card")
        assert resp.status_code == 200, resp.text
        return resp.json()

    # Owner and admin see exact finances on all three endpoints.
    for privileged in (HOST, ADMIN):
        world_map = world_shows_by_id(privileged)
        host_world = world_map[show_ids["host"]]
        assert host_world["venue_cost"] == 12345.0
        assert host_world["gate_revenue"] == 67890.0
        assert host_world["ppv_buys"] == 4321

        host_fed = fed_shows_by_id(privileged, feds[HOST])[show_ids["host"]]
        assert host_fed["venue_cost"] == 12345.0
        assert host_fed["gate_revenue"] == 67890.0

        host_card = show_card(privileged, show_ids["host"])["show"]
        assert host_card["venue_cost"] == 12345.0
        assert host_card["gate_revenue"] == 67890.0

    # Rival promoter in same world and outsider from another world get redacted finances for Host's show,
    # while non-financial show metadata remains intact.
    for unauthorized in (GUEST, OUTSIDER):
        for include_counts in (False, True):
            row = world_shows_by_id(unauthorized, include_counts=include_counts)[show_ids["host"]]
            assert "venue_cost" in row and row["venue_cost"] is None
            assert "gate_revenue" in row and row["gate_revenue"] is None
            assert "ppv_buys" in row and row["ppv_buys"] is None
            assert row["name"] == "Host Bash"
            assert row["venue"] == "Host Arena"
            assert row["capacity"] == 5000
            assert row["attendance"] == 4200
            assert row["overall_rating"] == 84.5
            assert row["tv_rating"] == 2.4

        fed_row = fed_shows_by_id(unauthorized, feds[HOST])[show_ids["host"]]
        assert "venue_cost" in fed_row and fed_row["venue_cost"] is None
        assert "gate_revenue" in fed_row and fed_row["gate_revenue"] is None
        assert fed_row["name"] == "Host Bash"
        assert fed_row["attendance"] == 4200

        card = show_card(unauthorized, show_ids["host"])
        assert "venue_cost" in card["show"] and card["show"]["venue_cost"] is None
        assert "gate_revenue" in card["show"] and card["show"]["gate_revenue"] is None
        assert card["show"]["name"] == "Host Bash"
        assert card["show"]["overall_rating"] == 84.5
        assert isinstance(card["segments"], list)

    # Rival still sees their own show finances.
    guest_world = world_shows_by_id(GUEST)[show_ids["guest"]]
    assert guest_world["venue_cost"] == 5500.0
    assert guest_world["gate_revenue"] == 21000.0
    assert guest_world["ppv_buys"] == 1200

    # Same-world players see AI-run federation show finances; outsiders do not.
    for member in (HOST, GUEST):
        npc_world = world_shows_by_id(member)[show_ids["npc"]]
        assert npc_world["venue_cost"] == 8000.0
        assert npc_world["gate_revenue"] == 33000.0
        assert npc_world["ppv_buys"] == 2500

        npc_fed = fed_shows_by_id(member, feds["npc"])[show_ids["npc"]]
        assert npc_fed["venue_cost"] == 8000.0
        assert npc_fed["gate_revenue"] == 33000.0

        npc_card = show_card(member, show_ids["npc"])["show"]
        assert npc_card["venue_cost"] == 8000.0
        assert npc_card["gate_revenue"] == 33000.0

    outsider_npc_world = world_shows_by_id(OUTSIDER)[show_ids["npc"]]
    assert outsider_npc_world["venue_cost"] is None
    assert outsider_npc_world["gate_revenue"] is None
    assert outsider_npc_world["ppv_buys"] is None
    outsider_npc_fed = fed_shows_by_id(OUTSIDER, feds["npc"])[show_ids["npc"]]
    assert outsider_npc_fed["venue_cost"] is None
    assert outsider_npc_fed["gate_revenue"] is None
    outsider_npc_card = show_card(OUTSIDER, show_ids["npc"])["show"]
    assert outsider_npc_card["venue_cost"] is None
    assert outsider_npc_card["gate_revenue"] is None


def test_list_world_shows_caches_federation_read_checks(world, monkeypatch):
    from api_gateway.routes import core_routes

    as_user, sessions, world_id, feds = world
    with sessions.begin() as db:
        for i in range(3):
            db.add(ShowDB(
                world_id=world_id,
                federation_id=feds[HOST],
                name=f"Host Weekly {i}",
                game_date=f"2026-01-1{i}",
                venue_cost=1000.0,
                gate_revenue=5000.0,
            ))
        for i in range(2):
            db.add(ShowDB(
                world_id=world_id,
                federation_id=feds["npc"],
                name=f"NPC Weekly {i}",
                game_date=f"2026-01-2{i}",
                venue_cost=2000.0,
                gate_revenue=6000.0,
            ))

    calls = []
    real_can_read = core_routes.can_read_federation

    def spy_can_read(db, user, w_id, fed_id):
        calls.append((w_id, fed_id))
        return real_can_read(db, user, w_id, fed_id)

    monkeypatch.setattr(core_routes, "can_read_federation", spy_can_read)

    resp = as_user(GUEST).get(f"/worlds/{world_id}/shows")
    assert resp.status_code == 200, resp.text
    rows = resp.json()
    distinct_feds = {row["federation_id"] for row in rows}
    assert len(rows) >= 5
    assert len(calls) == len(distinct_feds)

