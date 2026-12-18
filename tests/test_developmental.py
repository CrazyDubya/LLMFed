from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Developmental: open a school, scout prospects, train them and call them up."""

from datetime import date, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import school_service as school
from game_service.lifecycle_constants import DEBUT_MIN_WEEKS
from game_service.world_service import create_world, get_free_agents
from models.game_models import (
    Base, ContractDB, GameFederationDB, GameNarrativeLogDB, GameWrestlerDB, PlayerDB, SchoolDB, TraineeDB, UserDB,
)


def _log(*_args, **_kwargs):
    return None


async def _seed(db, history_years=0):
    world = await create_world(db, "School", world_config={"seed": 41}, history_years=history_years)
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).first()
    fed.is_npc, fed.budget = False, 300000
    for uid in ("u-boss", "u-out"):
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    await db.flush()
    db.add(PlayerDB(user_id="u-boss", world_id=world.id, player_type="promoter", federation_id=fed.id))
    await db.flush()
    return world, fed


@pytest.fixture
async def db():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    session = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield session
    finally:
        await session.close()
        await engine.dispose()


def _next_day(world, n=7):
    world.current_game_date = (date.fromisoformat(world.current_game_date) + timedelta(days=n)).isoformat()


async def test_open_scout_and_enroll(db):
    world, fed = await _seed(db)
    with pytest.raises(ValueError, match="Open a school first"):
        await school.scout(db, world, fed.id, "japan", "quick")
    await school.open_school(db, world, fed.id, _log)
    assert fed.budget == 300000 - school.LEVELS[1]["cost"]
    with pytest.raises(ValueError, match="already run a school"):
        await school.open_school(db, world, fed.id, _log)

    prospects = await school.scout(db, world, fed.id, "japan", "full")
    assert len(prospects) == 3
    for t in prospects:
        w = await db.get(GameWrestlerDB, t.wrestler_id)
        assert 18 <= w.age <= 23 and not w.is_active and w.experience_years == 0
        assert t.report_low <= t.potential <= t.report_high and t.report_high - t.report_low <= 20
    # Scouted prospects are nobody's free agents and on nobody's roster.
    assert not {t.wrestler_id for t in prospects} & {w.id for w in await get_free_agents(db, world.id)}
    with pytest.raises(ValueError, match="still on the road"):
        await school.scout(db, world, fed.id, "mexico", "quick")

    for t in prospects:
        await school.enroll(db, world, fed.id, t.id, _log)
    _next_day(world)
    more = await school.scout(db, world, fed.id, "mexico", "quick")
    assert len(more) == 2
    with pytest.raises(ValueError, match="school is full"):
        await school.enroll(db, world, fed.id, more[0].id, _log)
    await school.upgrade(db, world, fed.id)
    await school.enroll(db, world, fed.id, more[0].id, _log)
    assert len((await school.view(db, world, fed.id))["enrolled"]) == 4


async def test_a_quick_look_gives_a_wider_range(db):
    world, fed = await _seed(db)
    await school.open_school(db, world, fed.id, _log)
    quick = await school.scout(db, world, fed.id, "uk", "quick")
    assert all(t.report_low <= t.potential <= t.report_high for t in quick)
    assert all(t.report_high - t.report_low >= 15 for t in quick)


async def test_trainees_grow_toward_their_ceiling_and_get_called_up(db):
    world, fed = await _seed(db)
    await school.open_school(db, world, fed.id, _log)
    await school.upgrade(db, world, fed.id)
    await school.upgrade(db, world, fed.id)
    (t, *_rest) = await school.scout(db, world, fed.id, "japan", "full")
    t.potential = 80
    await school.enroll(db, world, fed.id, t.id, _log)
    w = await db.get(GameWrestlerDB, t.wrestler_id)
    await db.refresh(w, ["stats"])
    start = school.ring_average(w.stats)
    with pytest.raises(ValueError, match="isn't ready yet"):
        await school.call_up(db, world, fed.id, t.id, _log)

    budget = fed.budget
    for _ in range(DEBUT_MIN_WEEKS + 6):
        _next_day(world)
        await school.tick(db, world, world.current_game_date, _log)
    assert fed.budget < budget  # tuition comes out each week
    assert school.ring_average(w.stats) > start
    assert all((getattr(w.stats, s) or 0) <= 80 for s in school.TRAINED_STATS)
    assert school.is_ready(t, w.stats)

    await school.call_up(db, world, fed.id, t.id, _log)
    c = (await db.scalars(select(ContractDB).filter_by(wrestler_id=w.id, status="active"))).one()
    assert c.federation_id == fed.id and c.salary_weekly == school.ROOKIE_SALARY
    assert w.is_active and w.debut_date == world.current_game_date and w.career_phase == "rookie"
    assert t.status == "called_up" and (await db.get(SchoolDB, (await school._school(db, world.id, fed.id)).id)).graduates == 1
    assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB)) or 0) == 0  # _log here writes nothing; routes use the real logger


async def test_release_and_unsigned_prospects_drift_away(db):
    world, fed = await _seed(db)
    await school.open_school(db, world, fed.id, _log)
    a, b = await school.scout(db, world, fed.id, "south", "quick")
    await school.enroll(db, world, fed.id, a.id, _log)
    await school.release(db, world, fed.id, a.id)
    assert a.status == "released" and (await db.get(GameWrestlerDB, a.wrestler_id)).is_active
    assert a.wrestler_id in {w.id for w in await get_free_agents(db, world.id)}
    with pytest.raises(ValueError, match="already moved on"):
        await school.release(db, world, fed.id, a.id)
    _next_day(world, school.PROSPECT_SHELF_DAYS + 1)
    await school.tick(db, world, world.current_game_date, _log)
    assert b.status == "passed"


async def test_a_retired_legend_can_coach(db):
    world, fed = await _seed(db, history_years=10)
    await school.open_school(db, world, fed.id, _log)
    candidates = await school.coach_candidates(db, world, fed.id)
    legend = next(w for w in candidates if not w.is_active)
    await school.set_coach(db, world, fed.id, legend.id)
    assert (await school.view(db, world, fed.id))["school"]["coach"] == {"id": legend.id, "name": legend.name, "retired": True}
    outsider = (await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.world_id == world.id, GameWrestlerDB.id.notin_([w.id for w in candidates])))).first()
    with pytest.raises(ValueError, match="Pick a veteran"):
        await school.set_coach(db, world, fed.id, outsider.id)


async def test_money_runs_out(db):
    world, fed = await _seed(db)
    fed.budget = 1000
    with pytest.raises(ValueError, match="costs \\$25,000"):
        await school.open_school(db, world, fed.id, _log)


async def test_ai_promotions_run_schools_of_their_own(db):
    world, fed = await _seed(db)
    ai = (await db.scalars(select(GameFederationDB).where(GameFederationDB.world_id == world.id, GameFederationDB.id != fed.id))).first()
    ai.is_npc, ai.budget = True, 400000
    world.current_game_date = "2026-01-01"
    for _ in range(20 * 7):
        _next_day(world, 1)
        if date.fromisoformat(world.current_game_date).weekday() == 3:
            await school.tick(db, world, world.current_game_date, _log)
    assert await school._school(db, world.id, ai.id) is not None
    rows = list((await db.scalars(select(TraineeDB).filter_by(federation_id=ai.id))).all())
    assert any(r.status in ("enrolled", "called_up") for r in rows)


async def _scouted_names():
    engine = make_test_async_engine()
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    db = async_sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        world, fed = await _seed(db)
        await school.open_school(db, world, fed.id, _log)
        return [(await db.get(GameWrestlerDB, t.wrestler_id)).name for t in await school.scout(db, world, fed.id, "west", "full")]
    finally:
        await db.close()
        await engine.dispose()


async def test_the_same_seed_scouts_the_same_prospects():
    assert await _scouted_names() == await _scouted_names()


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "school.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        world, _fed = await _seed(db)
        wid = world.id
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("boss", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, wid, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


async def test_routes_round_trip(api):
    client, tokens, wid, sessions = api
    base = f"/game/worlds/{wid}/school"
    v = client.get(base, headers=tokens["boss"])
    assert v.status_code == 200 and v.json()["school"] is None
    assert client.get(base, headers=tokens["out"]).status_code == 404
    assert client.post(base, headers=tokens["out"]).status_code == 404

    assert client.post(f"{base}/scouting", headers=tokens["boss"],
                       json={"region": "japan", "depth": "full"}).status_code == 409
    assert client.post(base, headers=tokens["boss"]).json()["school"]["level"] == 1
    r = client.post(f"{base}/scouting", headers=tokens["boss"], json={"region": "japan", "depth": "full"})
    assert r.status_code == 200, r.text
    scouted = r.json()["scouted"]
    assert len(scouted) == 3 and "potential" not in scouted[0]
    tid = scouted[0]["id"]
    r = client.post(f"{base}/trainees/{tid}/enroll", headers=tokens["boss"])
    assert r.status_code == 200 and r.json()["enrolled"][0]["id"] == tid
    assert client.post(f"{base}/trainees/{tid}/call-up", headers=tokens["boss"]).status_code == 409
    assert client.post(f"{base}/trainees/nope/enroll", headers=tokens["boss"]).status_code == 404
    assert client.put(f"{base}/level", headers=tokens["boss"]).json()["school"]["level"] == 2
    assert client.put(f"{base}/coach", headers=tokens["boss"], json={"wrestler_id": "nope"}).status_code == 409
    r = client.delete(f"{base}/trainees/{tid}", headers=tokens["boss"])
    assert r.status_code == 200 and r.json()["enrolled"] == []
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).where(GameNarrativeLogDB.event_type == "school")) or 0) == 2
