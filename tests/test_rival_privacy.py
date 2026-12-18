"""In a shared world, a rival promoter can't read another promotion's private plans."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from unittest.mock import AsyncMock

from agent_service.database import get_db
from api_gateway import websocket_hub
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service.tick_feed import events_for
from game_service.world_ticker import WorldTicker
from models.core_models import PlayerDB, UserDB
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerActionDB

HOST, GUEST, ADMIN = "host", "guest", "admin"


@pytest.fixture
async def world(monkeypatch):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST, ADMIN):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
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
            async with sessions() as db:
                feds = {p.user_id: p.federation_id for p in await db.scalars(select(PlayerDB).filter_by(world_id=world_id))}
                feds["npc"] = (await db.execute(select(GameFederationDB.id).filter_by(world_id=world_id, is_npc=True))).first()[0]
            yield as_user, sessions, world_id, feds
    finally:
        await engine.dispose()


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


async def _queue_guest_signing(sessions, world_id, feds):
    async with sessions.begin() as db:
        signed = {c.wrestler_id for c in await db.scalars(select(ContractDB).filter_by(world_id=world_id, status="active"))}
        wrestler = next(w for w in await db.scalars(select(GameWrestlerDB).filter_by(world_id=world_id)) if w.id not in signed)
        guest = (await db.scalars(select(PlayerDB).filter_by(world_id=world_id, user_id=GUEST))).one()
        db.add(PlayerActionDB(
            world_id=world_id, player_id=guest.id, action_type="sign_wrestler",
            action_data={"wrestler_id": wrestler.id, "federation_id": feds[GUEST], "salary_weekly": 1500},
        ))


async def test_the_live_feed_keeps_a_rivals_own_moves_to_them(world):
    as_user, sessions, world_id, feds = world
    await _queue_guest_signing(sessions, world_id, feds)
    async with sessions() as db:
        day = (await WorldTicker(db, world_id).tick(1))["day_results"][-1]
        await db.commit()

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
