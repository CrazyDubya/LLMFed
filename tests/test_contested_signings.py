"""Two promotions going after the same wrestler on the same day."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker


from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import inter_federation_service
from game_service.multiplayer_service import OUTBID
from models.core_models import PlayerDB, UserDB, WorldDB
from models.db_models import Base
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, TalentOfferDB

HOST, GUEST = "host", "guest"


@pytest.fixture
async def world(monkeypatch):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (HOST, GUEST):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": HOST}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client

            response = as_user(HOST).post("/game/new-game", json={
                "world": {"name": "Rivals", "is_multiplayer": True, "max_players": 2, "world_config": {"seed": 11}},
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
            yield as_user, sessions, world_id, feds
    finally:
        await engine.dispose()


async def _free_agent(sessions, world_id):
    async with sessions() as db:
        signed = {c.wrestler_id for c in await db.scalars(select(ContractDB).filter_by(world_id=world_id, status="active"))}
        return next(
            w.id for w in await db.scalars(select(GameWrestlerDB).filter_by(world_id=world_id, is_active=True).order_by(GameWrestlerDB.id))
            if w.id not in signed
        )


async def _set_prestige(sessions, prestige):
    async with sessions.begin() as db:
        for fed_id, value in prestige.items():
            (await db.get(GameFederationDB, fed_id)).prestige = value


def _sign(as_user, user, world_id, fed_id, wrestler_id, salary):
    response = as_user(user).post(f"/game/worlds/{world_id}/actions", json={
        "action_type": "sign_wrestler",
        "action_data": {"wrestler_id": wrestler_id, "federation_id": fed_id, "salary_weekly": salary},
    })
    assert response.status_code == 202, response.text
    return response.json()["id"]


def _outcome(as_user, user, world_id, action_id):
    action = next(a for a in as_user(user).get(f"/game/worlds/{world_id}/actions").json() if a["id"] == action_id)
    return action["status"], action["result"]


async def _signed_to(sessions, world_id, wrestler_id):
    async with sessions() as db:
        return [c.federation_id for c in await db.scalars(select(ContractDB).filter_by(world_id=world_id, wrestler_id=wrestler_id, status="active"))]


async def _resolve(as_user, sessions, world_id, feds, host_salary, guest_salary, prestige=None):
    if prestige:
        await _set_prestige(sessions, {feds[HOST]: prestige[0], feds[GUEST]: prestige[1]})
    wrestler_id = await _free_agent(sessions, world_id)
    host_action = _sign(as_user, HOST, world_id, feds[HOST], wrestler_id, host_salary)
    guest_action = _sign(as_user, GUEST, world_id, feds[GUEST], wrestler_id, guest_salary)
    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200
    return wrestler_id, host_action, guest_action


async def test_the_higher_salary_wins_even_when_asked_second(world):
    as_user, sessions, world_id, feds = world
    wrestler_id, host_action, guest_action = await _resolve(
        as_user, sessions, world_id, feds, 1500, 2500, prestige=(90, 10),
    )
    assert await _signed_to(sessions, world_id, wrestler_id) == [feds[GUEST]]
    assert _outcome(as_user, GUEST, world_id, guest_action)[0] == "completed"
    status, result = _outcome(as_user, HOST, world_id, host_action)
    assert status == "failed"
    assert result == {"error": OUTBID}
    assert "2500" not in str(result)


async def test_on_equal_pay_the_more_prestigious_promotion_wins(world):
    as_user, sessions, world_id, feds = world
    wrestler_id, host_action, guest_action = await _resolve(
        as_user, sessions, world_id, feds, 2000, 2000, prestige=(40, 70),
    )
    assert await _signed_to(sessions, world_id, wrestler_id) == [feds[GUEST]]
    assert _outcome(as_user, HOST, world_id, host_action) == ("failed", {"error": OUTBID})


async def test_on_equal_pay_and_prestige_whoever_asked_first_wins(world):
    as_user, sessions, world_id, feds = world
    wrestler_id, host_action, guest_action = await _resolve(
        as_user, sessions, world_id, feds, 2000, 2000, prestige=(60, 60),
    )
    assert await _signed_to(sessions, world_id, wrestler_id) == [feds[HOST]]
    assert _outcome(as_user, GUEST, world_id, guest_action) == ("failed", {"error": OUTBID})


async def test_other_failures_keep_their_own_reason(world):
    as_user, sessions, world_id, feds = world
    wrestler_id = await _free_agent(sessions, world_id)
    action = _sign(as_user, HOST, world_id, feds[HOST], wrestler_id, 1500)
    async with sessions.begin() as db:
        db.add(ContractDB(
            world_id=world_id, wrestler_id=wrestler_id, federation_id=feds[GUEST],
            salary_weekly=900, start_date="2026-01-01", is_exclusive=True,
        ))
    as_user(HOST).post(f"/game/worlds/{world_id}/tick")
    assert _outcome(as_user, HOST, world_id, action) == ("failed", {"error": "Wrestler already under contract"})


async def test_rival_buyouts_go_to_the_better_offer(world):
    as_user, sessions, world_id, feds = world
    await _set_prestige(sessions, {feds[HOST]: 90, feds[GUEST]: 10})
    market = as_user(HOST).get(f"/game/worlds/{world_id}/federations/{feds[HOST]}/talent-offers").json()
    target = next(t for t in market["targets"] if t["buyout_fee"] is not None)
    offers = {}
    for user, bump in ((HOST, 100), (GUEST, 600)):
        response = as_user(user).post(f"/game/worlds/{world_id}/federations/{feds[user]}/talent-offers", json={
            "wrestler_id": target["wrestler_id"], "kind": "buyout", "salary_offered": target["salary_weekly"] + bump,
        })
        assert response.status_code == 201, response.text
        offers[user] = response.json()["id"]

    assert as_user(HOST).post(f"/game/worlds/{world_id}/tick").status_code == 200
    assert await _signed_to(sessions, world_id, target["wrestler_id"]) == [feds[GUEST]]
    async with sessions() as db:
        lost = await db.get(TalentOfferDB, offers[HOST])
        assert (lost.status, lost.outcome) == ("rejected", OUTBID)
        assert (await db.get(TalentOfferDB, offers[GUEST])).status == "accepted"


async def test_a_free_agent_weighs_rival_offers_best_first(world, monkeypatch):
    as_user, sessions, world_id, feds = world
    await _set_prestige(sessions, {feds[HOST]: 50, feds[GUEST]: 50})
    wrestler_id = await _free_agent(sessions, world_id)
    async with sessions.begin() as db:
        free_agent = await db.get(GameWrestlerDB, wrestler_id)
        free_agent.is_npc, free_agent.popularity = True, 50  # a star is pickier and could turn both down
        for fed, salary in ((feds[HOST], 1200), (feds[GUEST], 3000)):
            db.add(TalentOfferDB(
                world_id=world_id, federation_id=fed, wrestler_id=wrestler_id,
                salary_offered=salary, offered_date="2026-01-01",
            ))
    monkeypatch.setattr(inter_federation_service.random, "random", lambda: 0.0)  # always says yes

    async with sessions() as db:
        world_row = await db.get(WorldDB, world_id)
        await inter_federation_service.process_talent_offers(
            db, world_row, [], lambda *args, **kwargs: None, world_row.current_game_date,
        )
        await db.commit()

    assert await _signed_to(sessions, world_id, wrestler_id) == [feds[GUEST]]
    async with sessions() as db:
        by_fed = {o.federation_id: (o.status, o.outcome) for o in await db.scalars(select(TalentOfferDB).filter_by(wrestler_id=wrestler_id))}
    assert by_fed[feds[GUEST]][0] == "accepted"
    assert by_fed[feds[HOST]] == ("rejected", OUTBID)
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(ContractDB).filter_by(wrestler_id=wrestler_id, status="terminated")) or 0) == 0
