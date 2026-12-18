from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Backstage incidents: what happens, how the promoter handles it, and what doing nothing costs."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import incident_service as incidents
from game_service import injuries
from game_service.wrestler_lifecycle_service import recover_injury
from models.db_models import Base
from models.game_models import (
    BackstageIncidentDB, ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, StorylineDB, UserDB, WorldDB,
    WrestlerRelationshipDB,
)

TODAY = "2026-04-01"


class Feed:
    def __init__(self):
        self.lines = []

    def __call__(self, text, **kwargs):
        self.lines.append((text, kwargs))


async def _world(db, seed=None):
    config = {"seed": seed} if seed is not None else {}
    db.add(WorldDB(id="w", name="Locker Room", current_game_date=TODAY, world_config=config))
    for fid, npc in (("home", False), ("away", False), ("ai", True)):
        db.add(GameFederationDB(id=fid, world_id="w", name=fid.title(), short_name=fid.upper(), is_npc=npc,
                                budget=100_000))
    await db.flush()
    for user, fid in (("u-home", "home"), ("u-away", "away")):
        db.add(UserDB(id=user, username=user, email=f"{user}@example.test", password_hash="x"))
        await db.flush()
        db.add(PlayerDB(user_id=user, world_id="w", player_type="promoter", federation_id=fid))
    await db.flush()


async def _wrestler(db, wid, fed, *, morale=75, years=8, salary=2000):
    db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), morale=morale, experience_years=years,
                          career_phase="rookie" if years <= 1 else "prime"))
    await db.flush()
    db.add(ContractDB(id=f"c-{wid}", world_id="w", federation_id=fed, wrestler_id=wid, status="active",
                      salary_weekly=salary, start_date="2026-01-01", end_date="2027-01-01"))
    await db.flush()


async def _roster(db, fed, n, **kw):
    for i in range(n):
        await _wrestler(db, f"{fed}{i}", fed, **kw)


async def _session(seed=None):
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    await _world(session, seed)
    return engine, session


@pytest.fixture
async def db():
    engine, session = await _session()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


@pytest.fixture
def always(monkeypatch):
    """Make something happen every day."""
    monkeypatch.setattr(incidents, "BASE_CHANCE", 1.0)
    monkeypatch.setattr(incidents, "MAX_CHANCE", 1.0)


async def _w(db):
    return await db.get(WorldDB, "w")


async def _incident(db, kind="fight", a="home0", b="home1", fed="home", on=TODAY):
    row = BackstageIncidentDB(world_id="w", federation_id=fed, kind=kind, wrestler_id=a,
                              other_id=b if kind != "no_show" else None, occurred_on=on,
                              summary=f"{a} {kind} {b}.", status="open")
    db.add(row)
    await db.flush()
    return row


async def test_only_promotions_a_person_runs_have_incidents(db, always):
    await _roster(db, "home", 4)
    await _roster(db, "away", 4)
    await _roster(db, "ai", 4)
    feed = Feed()
    new = await incidents.tick(db, await _w(db), TODAY, feed)
    assert {i.federation_id for i in new} == {"home", "away"}
    assert all(line[1]["federation_ids"] in (["home"], ["away"]) for line in feed.lines)
    assert all(line[0].startswith("[LOCKER ROOM]") for line in feed.lines)


async def test_the_setting_turns_them_off(db, always):
    await _roster(db, "home", 4)
    (await _w(db)).world_config = {incidents.SETTING: False}
    assert await incidents.tick(db, await _w(db), TODAY, Feed()) == []


async def test_unhappy_rooms_have_more_trouble(db):
    await _roster(db, "home", 4, morale=80)
    happy = incidents.daily_chance(await incidents._roster(db, "home"))
    for w in await incidents._roster(db, "home"):
        w.morale = 20
    assert incidents.daily_chance(await incidents._roster(db, "home")) > happy
    assert incidents.daily_chance(await incidents._roster(db, "home")) <= incidents.MAX_CHANCE


async def test_no_more_than_two_open_at_once(db, always):
    await _roster(db, "home", 8)
    for day in ("2026-04-01", "2026-04-02", "2026-04-03", "2026-04-04"):
        await incidents.tick(db, await _w(db), day, Feed())
    assert len(await incidents.open_incidents(db, "home")) == incidents.MAX_OPEN


async def test_seeded_worlds_have_the_same_trouble(always):
    async def run():
        engine, session = await _session(seed=1234)
        try:
            await _roster(session, "home", 6)
            await _wrestler(session, "rookie", "home", years=0)
            out = []
            for day in ("2026-04-01", "2026-04-02", "2026-04-03", "2026-04-04", "2026-04-05"):
                for row in await incidents.tick(session, await session.get(WorldDB, "w"), day, Feed()):
                    out.append((day, row.kind, row.wrestler_id, row.other_id, row.summary))
                    row.status = "handled"  # keep the room open for more
            return out
        finally:
            await session.close()
            await engine.dispose()

    first = await run()
    assert first
    assert await run() == first


async def test_a_fight_costs_trust_and_morale(db, always, monkeypatch):
    await _roster(db, "home", 2, morale=60)
    monkeypatch.setattr(incidents.random, "choice", lambda seq: "fight" if seq is incidents.KINDS else seq[0])
    row = await incidents.roll(db, await _w(db), await db.get(GameFederationDB, "home"), TODAY)
    assert row.kind == "fight" and row.other_id
    rel = (await db.scalars(select(WrestlerRelationshipDB))).one()
    assert rel.trust_level == 50 - incidents.FIGHT_TRUST_HIT
    assert rel.real_relationship == "enemies"
    assert (await db.get(GameWrestlerDB, row.wrestler_id)).morale == 57


async def test_pranks_land_on_rookies(db, always, monkeypatch):
    await _roster(db, "home", 3)
    await _wrestler(db, "kid", "home", years=0)
    monkeypatch.setattr(incidents.random, "choice", lambda seq: "prank" if seq is incidents.KINDS else seq[0])
    row = await incidents.roll(db, await _w(db), await db.get(GameFederationDB, "home"), TODAY)
    assert row.kind == "prank"
    assert row.other_id == "kid"
    assert row.wrestler_id != "kid"
    assert (await db.get(GameWrestlerDB, "kid")).morale == 70


async def test_a_fine_is_a_weeks_pay(db):
    await _roster(db, "home", 2, salary=3200)
    row = await _incident(db)
    budget = (await db.get(GameFederationDB, "home")).budget
    await incidents.respond(db, row, "fine", TODAY)
    assert row.status == "handled" and row.response == "fine"
    assert row.fine_amount == 3200
    assert (await db.get(GameFederationDB, "home")).budget == budget + 3200
    assert (await db.get(GameWrestlerDB, "home0")).morale == 69
    assert (await db.get(GameWrestlerDB, "home1")).morale == 78


async def test_a_small_salary_still_pays_the_minimum_fine(db):
    await _roster(db, "home", 2, salary=200)
    row = await _incident(db, "no_show")
    await incidents.respond(db, row, "fine", TODAY)
    assert row.fine_amount == incidents.MIN_FINE


async def test_a_suspension_sits_them_out_and_they_come_back_rested(db):
    await _roster(db, "home", 2)
    row = await _incident(db)
    await incidents.respond(db, row, "suspend", TODAY, weeks=3)
    a = await db.get(GameWrestlerDB, "home0")
    assert a.is_injured and a.injury["plan"] == "suspended"
    assert a.injury_return_date == "2026-04-22" == row.suspended_until
    assert injuries.describe(a.injury) == "suspension"
    with pytest.raises(ValueError, match="suspended"):
        injuries._check_hurt(a, TODAY)
    a.condition = 40
    assert recover_injury(a, "2026-04-22")
    assert not a.is_injured and a.injury is None and a.condition == 100


async def test_suspensions_run_one_to_four_weeks(db):
    await _roster(db, "home", 2)
    row = await _incident(db)
    with pytest.raises(incidents.IncidentError):
        await incidents.respond(db, row, "suspend", TODAY, weeks=6)
    assert row.status == "open"


async def test_a_storyline_takes_it_to_tv(db):
    await _roster(db, "home", 2)
    row = await _incident(db)
    await incidents.respond(db, row, "storyline", TODAY)
    story = await db.get(StorylineDB, row.storyline_id)
    assert story is not None and story.storyline_type == "feud"
    assert "Bad Blood" in story.name
    rel = (await db.scalars(select(WrestlerRelationshipDB))).one()
    assert rel.rivalry_heat == incidents.STORYLINE_HEAT


async def test_a_missed_show_cant_be_a_storyline(db):
    await _roster(db, "home", 2)
    row = await _incident(db, "no_show")
    assert "storyline" not in incidents.allowed(row)
    with pytest.raises(incidents.IncidentError, match="storyline"):
        await incidents.respond(db, row, "storyline", TODAY)


async def test_handled_once(db):
    await _roster(db, "home", 2)
    row = await _incident(db)
    await incidents.respond(db, row, "talk", TODAY)
    with pytest.raises(incidents.IncidentError, match="already"):
        await incidents.respond(db, row, "fine", TODAY)


async def test_a_refusal_keeps_them_apart_until_its_settled(db):
    await _roster(db, "home", 3)
    row = await _incident(db, "refusal")
    with pytest.raises(incidents.IncidentError, match="refuses to work with"):
        await incidents.check_booking(db, "home", ["home0", "home2", "home1"])
    await incidents.check_booking(db, "home", ["home0", "home2"])
    await incidents.respond(db, row, "talk", TODAY)
    await incidents.check_booking(db, "home", ["home0", "home1"])


async def test_left_a_week_it_is_ignored_and_the_room_notices(db):
    await _roster(db, "home", 3)
    row = await _incident(db, on="2026-03-20")
    feed = Feed()
    await incidents.tick(db, await _w(db), TODAY, feed)
    assert row.status == "ignored"
    assert (await db.get(GameWrestlerDB, "home0")).morale == 77
    assert (await db.get(GameWrestlerDB, "home1")).morale == 72
    assert (await db.get(GameWrestlerDB, "home2")).morale == 74
    assert any("nothing done" in line[0] for line in feed.lines)


async def test_someone_leaving_drops_it(db):
    await _roster(db, "home", 3)
    row = await _incident(db)
    (await db.get(ContractDB, "c-home1")).status = "released"
    await incidents.tick(db, await _w(db), TODAY, Feed())
    assert row.status == "void"


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "incidents.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions.begin() as db:
        await _world(db)
        await _roster(db, "home", 3)
        db.add(BackstageIncidentDB(id="inc", world_id="w", federation_id="home", kind="fight", wrestler_id="home0",
                                   other_id="home1", occurred_on=TODAY, summary="A fight.", status="open"))
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("home", "away")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def test_the_promoter_sees_and_handles_their_own(api):
    client, tokens = api
    page = client.get("/game/federations/home/incidents", headers=tokens["home"])
    assert page.status_code == 200, page.text
    body = page.json()
    assert body["enabled"] is True
    assert [i["id"] for i in body["open"]] == ["inc"]
    assert body["open"][0]["responses"] == ["fine", "suspend", "talk", "storyline"]
    assert body["open"][0]["ignored_on"] == "2026-04-08"

    assert client.get("/game/federations/home/incidents", headers=tokens["away"]).status_code in (403, 404)
    refused = client.post("/game/incidents/inc/respond", json={"response": "talk"}, headers=tokens["away"])
    assert refused.status_code in (403, 404)

    done = client.post("/game/incidents/inc/respond", json={"response": "suspend", "weeks": 2},
                       headers=tokens["home"])
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "handled" and done.json()["suspended_until"] == "2026-04-15"
    again = client.post("/game/incidents/inc/respond", json={"response": "talk"}, headers=tokens["home"])
    assert again.status_code == 409
    assert client.post("/game/incidents/inc/respond", json={"response": "suspend", "weeks": 9},
                       headers=tokens["home"]).status_code == 422
