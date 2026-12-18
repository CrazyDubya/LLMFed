"""The business office: ticket prices, production, TV talks with a network, and sponsors."""

from tests.conftest import make_test_async_engine
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker

from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import TokenData, get_current_user
from game_service import business_office, llm_policy
from game_service.world_ticker import WorldTicker
from models.core_models import UserDB, WorldDB
from models.db_models import Base
from models.game_models import GameFederationDB, MatchDB, ShowDB

OWNER, RIVAL = "owner", "rival"


@pytest.fixture
async def api(monkeypatch):
    monkeypatch.setenv("LLMFED_LEAGUE_CLOCK", "off")
    monkeypatch.setenv("LLMFED_USE_LLM", "false")
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    async with sessions.begin() as db:
        for uid in (OWNER, RIVAL):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="unused"))

    async def _override_get_db():
        async with sessions() as db:
            yield db

    who = {"id": OWNER}
    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: TokenData(user_id=who["id"]))
    try:
        with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as client:
            def as_user(user_id):
                who["id"] = user_id
                return client
            yield as_user, sessions
    finally:
        await engine.dispose()


def _world(as_user, user=OWNER, seed=5):
    response = as_user(user).post("/game/new-game", json={
        "world": {"name": f"{user} world", "world_config": {"seed": seed}},
        "player": {"player_type": "promoter", "federation_name": f"{user} Wrestling"},
    })
    assert response.status_code == 201, response.text
    body = response.json()
    return body["world_id"], body["federation_id"]


def _office(as_user, fid, user=OWNER):
    return as_user(user).get(f"/game/federations/{fid}/business")


def test_the_office_belongs_to_its_promoter_alone(api):
    as_user, _ = api
    _, fid = _world(as_user)
    _world(as_user, RIVAL, seed=6)

    view = _office(as_user, fid)
    assert view.status_code == 200, view.text
    body = view.json()
    assert body["ticket_level"] == "standard" and body["production_level"] == "standard"
    assert body["tv_contract"] is None and body["sponsors"] == []

    assert _office(as_user, fid, RIVAL).status_code == 403
    assert as_user(RIVAL).post(f"/game/federations/{fid}/business/tv", json={"move": "open"}).status_code == 403


async def test_ticket_prices_trade_seats_for_money(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    from game_service import viewership_service as vs

    async with sessions() as db:
        fed = await db.get(GameFederationDB, fid)
        show = ShowDB(world_id=wid, federation_id=fid, name="Test", show_type="weekly", game_date="2025-01-01",
                      capacity=5000)
        fed.prestige = 40  # leave room above and below the fill rate

        async def gate():
            import random
            random.seed(1)
            return await vs.calculate_attendance(db, show, fed, 50.0)

        standard = await gate()
        await business_office.set_levers(db, fed, "cheap", None)
        cheap = await gate()
        await business_office.set_levers(db, fed, "premium", None)
        premium = await gate()

    assert cheap[0] > standard[0] > premium[0]  # seats filled
    assert cheap[1] < standard[1] < premium[1]  # price per head


async def test_lavish_production_lifts_a_show_and_costs_money_each_sunday(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    assert as_user(OWNER).put(f"/game/federations/{fid}/business/levers",
                              json={"production_level": "lavish"}).status_code == 200
    bad = as_user(OWNER).put(f"/game/federations/{fid}/business/levers", json={"ticket_level": "free"})
    assert bad.status_code == 422

    async with sessions() as db:
        assert await business_office.production_lift(db, fid) == 0.2
        world = await db.get(WorldDB, wid)
        fed = await db.get(GameFederationDB, fid)
        extra = await business_office.settle_week(db, world, fed, salaries=1000, operations=5000, shows_net=0)
        assert extra == {"income": 0, "expense": 9000.0}
        sheet = (await business_office.row(db, fid)).last_week
        assert sheet["costs"]["production"] == 9000.0 and sheet["net"] == -15000.0


async def test_tv_talks_open_counter_and_sign(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    tv = f"/game/federations/{fid}/business/tv"

    assert as_user(OWNER).post(tv, json={"move": "accept"}).status_code == 409  # nothing open yet
    opened = as_user(OWNER).post(tv, json={"move": "open"}).json()
    talks = opened["tv_talks"]
    assert talks["status"] == "open" and talks["exec_line"] and talks["counters_left"] == 2
    assert "ceiling" not in talks and "value" not in talks  # the network's limit stays hidden
    assert as_user(OWNER).post(tv, json={"move": "open"}).status_code == 409

    offer = talks["offer"]
    countered = as_user(OWNER).post(tv, json={"move": "counter", "ask": offer * 1.3}).json()
    assert countered["tv_talks"]["offer"] > offer or countered["tv_contract"]

    if countered["tv_contract"] is None:
        signed = as_user(OWNER).post(tv, json={"move": "accept"}).json()
    else:
        signed = countered
    deal = signed["tv_contract"]
    assert deal["weekly_fee"] >= offer and deal["days_left"] == business_office.CONTRACT_DAYS
    async with sessions() as db:
        assert (await db.get(GameFederationDB, fid)).tv_deal_value == deal["weekly_fee"]
        assert await business_office.has_contract(db, fid)


def test_greedy_asks_end_talks_and_the_networks_wait(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    tv = f"/game/federations/{fid}/business/tv"
    offer = as_user(OWNER).post(tv, json={"move": "open"}).json()["tv_talks"]["offer"]

    walked = as_user(OWNER).post(tv, json={"move": "counter", "ask": offer * 10}).json()
    assert walked["tv_talks"]["status"] == "walked" and walked["tv_contract"] is None
    assert walked["tv_talks"]["days_until_new_talks"] == business_office.TALKS_COOLDOWN_DAYS
    again = as_user(OWNER).post(tv, json={"move": "open"})
    assert again.status_code == 409


async def test_three_weak_ratings_trigger_the_clause(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    tv = f"/game/federations/{fid}/business/tv"
    as_user(OWNER).post(tv, json={"move": "open"})
    fee = as_user(OWNER).post(tv, json={"move": "accept"}).json()["tv_contract"]["weekly_fee"]

    async with sessions() as db:
        world = await db.get(WorldDB, wid)
        fed = await db.get(GameFederationDB, fid)
        for i in range(3):
            db.add(ShowDB(world_id=wid, federation_id=fid, name=f"Flop {i}", show_type="weekly",
                          game_date=f"2099-01-0{i + 1}", is_completed=True, tv_rating=0.1, overall_rating=1.0))
        await db.flush()
        notes = []
        await business_office.settle_week(db, world, fed, salaries=0, operations=0, shows_net=0, notify=notes.append)
        contract = (await business_office.row(db, fid)).tv_contract
        assert contract["weekly_fee"] == round(fee - round(fee * 0.2, -2), -2)
        assert contract["strikes"] == 0
        assert fed.tv_deal_value == contract["weekly_fee"]
        assert any("ratings clause" in n for n in notes)


async def test_sponsors_come_with_conditions(api):
    as_user, sessions = api
    wid, fid = _world(as_user)

    async with sessions() as db:
        world = await db.get(WorldDB, wid)
        fed = await db.get(GameFederationDB, fid)
        office = await business_office.get_or_create(db, fed)
        office.sponsors = [
            {"id": "fam", "name": "Sunny Valley Cereal", "kind": "family", "weekly": 5000, "status": "offered",
             "condition": "No hardcore", "misses": 0},
            {"id": "rat", "name": "Voltage Energy Drink", "kind": "ratings", "weekly": 4000, "status": "offered",
             "condition": "3 stars", "min_rating": 3.0, "misses": 0},
        ]
        await db.commit()

    sponsors = f"/game/federations/{fid}/business/sponsors"
    for sid in ("fam", "rat"):
        assert as_user(OWNER).post(sponsors, json={"sponsor_id": sid, "action": "accept"}).status_code == 200
    assert as_user(OWNER).post(sponsors, json={"sponsor_id": "fam", "action": "accept"}).status_code == 409
    assert as_user(OWNER).post(sponsors, json={"sponsor_id": "nope", "action": "end"}).status_code == 409

    async with sessions() as db:
        world = await db.get(WorldDB, wid)
        fed = await db.get(GameFederationDB, fid)
        show = ShowDB(world_id=wid, federation_id=fid, name="Carnage", show_type="weekly", game_date="2099-02-01",
                      is_completed=True, overall_rating=2.0, tv_rating=2.0)
        db.add(show)
        await db.flush()
        await business_office.after_show(db, show, [MatchDB(world_id=wid, match_type="cage")])
        extra = await business_office.settle_week(db, world, fed, salaries=0, operations=0, shows_net=0)
        assert extra["income"] == 4000  # the family sponsor left before Sunday
        office = await business_office.row(db, fid)
        by_id = {s["id"]: s for s in office.sponsors}
        assert by_id["fam"]["status"] == "left"
        assert by_id["rat"]["misses"] == 1 and by_id["rat"]["status"] == "signed"
        assert any("Sunny Valley" in n for n in office.last_week["notes"])

        db.add(ShowDB(world_id=wid, federation_id=fid, name="Dull", show_type="weekly", game_date="2099-02-08",
                      is_completed=True, overall_rating=2.1, tv_rating=2.0))
        await db.flush()
        await business_office.settle_week(db, world, fed, salaries=0, operations=0, shows_net=0)
        by_id = {s["id"]: s for s in (await business_office.row(db, fid)).sponsors}
        assert by_id["rat"]["status"] == "left"


async def test_an_untouched_office_changes_nothing_about_a_week(api):
    as_user, sessions = api
    wid, fid = _world(as_user)
    async with sessions() as db:
        assert await business_office.row(db, fid) is None
        await WorldTicker(db, wid).tick(7)
        await db.commit()
        # No office was opened, so the ticker made no row and paid nothing extra.
        assert await business_office.row(db, fid) is None


async def test_the_exec_line_uses_the_ai_only_when_the_world_allows_it(api, monkeypatch):
    as_user, sessions = api
    wid, fid = _world(as_user)
    calls = []

    def fake_call(system, user, fallback, **kw):
        calls.append(kw.get("feature"))
        return "\"Big number, big expectations.\""

    monkeypatch.setattr("game_service.character_agent._llm_call", fake_call)
    async with sessions() as db:
        fed = await db.get(GameFederationDB, fid)
        line, from_ai = business_office._exec_line(fed, "Blacktop TV", 30000)
        assert not from_ai and calls == []  # LLM is off in tests
        monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == "business_exec")
        line, from_ai = business_office._exec_line(fed, "Blacktop TV", 30000)
        assert from_ai and calls == ["business_exec"] and "Big number" in line
    assert "business_exec" in llm_policy.KEY_MOMENT_FEATURES
