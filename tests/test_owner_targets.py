"""Owner targets: the board's quarterly goals for a player-run promotion."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from game_service import owner_target_service as ots
from models.game_models import Base, GameFederationDB, OwnerTargetDB, ShowDB, WorldDB


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _seed(db, npc=False):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-04-01"))
    fed = GameFederationDB(id="f", world_id="w", name="Night Fight", is_npc=npc, prestige=50, budget=100_000.0)
    db.add(fed)
    await db.flush()
    return fed


async def _show(db, i, day, rating, attendance, capacity=1000):
    db.add(ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"Show {i}", game_date=day,
                  is_completed=True, overall_rating=rating, attendance=attendance, capacity=capacity))
    await db.flush()


def _log():
    events = []
    return events, lambda kind, text, who, importance: events.append((kind, text, importance))


@pytest.mark.parametrize("day,expected", [
    ("2026-01-01", ("2026-Q1", "2026-01-01", "2026-03-31")),
    ("2026-05-17", ("2026-Q2", "2026-04-01", "2026-06-30")),
    ("2026-12-31", ("2026-Q4", "2026-10-01", "2026-12-31")),
])
def test_quarters_follow_the_calendar(day, expected):
    assert ots.quarter_of(day) == expected


@pytest.mark.asyncio
async def test_a_new_promotion_gets_starting_targets(db):
    fed = await _seed(db)
    row = await ots.current(db, fed, "2026-04-01")
    assert row.quarter == "2026-Q2" and row.start_budget == 100_000.0
    assert {k: t["goal"] for k, t in row.targets.items()} == {"rating": 2.8, "fill": 0.6, "money": 0.0}
    assert (await ots.current(db, fed, "2026-05-01")).id == row.id  # one row per quarter


@pytest.mark.asyncio
async def test_targets_build_on_last_quarter(db):
    fed = await _seed(db)
    await _show(db, 1, "2026-02-01", 3.0, 700)
    await _show(db, 2, "2026-03-01", 3.4, 900)
    goals = (await ots.current(db, fed, "2026-04-01")).targets
    assert goals["rating"]["goal"] == 3.3 and goals["rating"]["last_quarter"] == 3.2
    assert goals["fill"]["goal"] == 0.83 and goals["fill"]["last_quarter"] == 0.8


@pytest.mark.asyncio
async def test_targets_stay_within_their_bounds(db):
    fed = await _seed(db)
    await _show(db, 1, "2026-03-01", 4.9, 1000)
    goals = (await ots.current(db, fed, "2026-04-01")).targets
    assert goals["rating"]["goal"] == ots.RATING_CAP and goals["fill"]["goal"] == ots.FILL_CAP


@pytest.mark.asyncio
async def test_ai_promotions_have_no_board(db):
    fed = await _seed(db, npc=True)
    assert await ots.current(db, fed, "2026-04-01") is None
    assert await ots.view(db, fed, "2026-04-01") == {"federation_id": "f", "has_board": False, "current": None,
                                                     "history": []}


@pytest.mark.asyncio
async def test_progress_shows_through_the_quarter(db):
    fed = await _seed(db)
    await ots.current(db, fed, "2026-04-01")
    await _show(db, 1, "2026-04-10", 3.0, 650)
    fed.budget = 95_000.0
    view = await ots.view(db, fed, "2026-04-20")
    cur = view["current"]
    assert cur["quarter"] == "2026-Q2" and cur["shows"] == 1 and cur["days_left"] == 71
    by_key = {t["key"]: t for t in cur["targets"]}
    assert by_key["rating"]["actual"] == 3.0 and by_key["rating"]["met"] is True
    assert by_key["fill"]["actual"] == 0.65 and by_key["fill"]["met"] is True
    assert by_key["money"]["actual"] == -5000.0 and by_key["money"]["met"] is False


@pytest.mark.asyncio
async def test_a_clean_sweep_pays_three_bonuses_and_a_point_of_prestige(db):
    fed = await _seed(db)
    await ots.current(db, fed, "2026-04-01")
    await _show(db, 1, "2026-05-01", 3.5, 900)
    fed.budget = 120_000.0
    events, log = _log()
    lines = await ots.tick(db, await db.get(WorldDB, "w"), "2026-07-01", log)
    graded = (await db.scalars(select(OwnerTargetDB).filter_by(quarter="2026-Q2"))).one()
    assert graded.status == "graded" and graded.reward == 30_000.0 and "every target met" in graded.verdict
    assert fed.budget == 150_000.0 and fed.prestige == 51
    assert lines == [graded.verdict] and events[0][0] == "owner_targets"
    nxt = (await db.scalars(select(OwnerTargetDB).filter_by(quarter="2026-Q3"))).one()
    assert nxt.start_budget == 150_000.0 and nxt.targets["rating"]["goal"] == 3.6


@pytest.mark.asyncio
async def test_missing_most_targets_brings_a_warning_and_no_firing(db):
    fed = await _seed(db)
    await ots.current(db, fed, "2026-04-01")
    await _show(db, 1, "2026-05-01", 2.0, 300)
    fed.budget = 90_000.0
    events, log = _log()
    await ots.tick(db, await db.get(WorldDB, "w"), "2026-07-02", log)
    graded = (await db.scalars(select(OwnerTargetDB).filter_by(quarter="2026-Q2"))).one()
    assert graded.reward == 0 and "unhappy" in graded.verdict and fed.is_active is not False
    assert events[0][2] == 7 and fed.budget == 90_000.0


@pytest.mark.asyncio
async def test_a_quarter_with_no_shows_meets_only_what_money_allows(db):
    fed = await _seed(db)
    await ots.current(db, fed, "2026-04-01")
    _events, log = _log()
    await ots.tick(db, await db.get(WorldDB, "w"), "2026-07-01", log)
    graded = (await db.scalars(select(OwnerTargetDB).filter_by(quarter="2026-Q2"))).one()
    assert graded.results["targets"]["rating"]["met"] is None
    assert graded.results["targets"]["money"]["met"] is True and graded.reward == 10_000.0


@pytest.mark.asyncio
async def test_grading_happens_once(db):
    fed = await _seed(db)
    await ots.current(db, fed, "2026-04-01")
    _events, log = _log()
    await ots.tick(db, await db.get(WorldDB, "w"), "2026-07-01", log)
    budget = fed.budget
    await ots.tick(db, await db.get(WorldDB, "w"), "2026-07-02", log)
    assert fed.budget == budget
    assert await db.scalar(select(func.count()).select_from(OwnerTargetDB).filter_by(status="graded")) == 1


@pytest.mark.asyncio
async def test_bonus_scales_with_prestige_but_never_below_half(db):
    fed = await _seed(db)
    fed.prestige = 100
    assert ots.bonus_per_target(fed) == 20_000.0
    fed.prestige = 5
    assert ots.bonus_per_target(fed) == 5_000.0


@pytest.mark.asyncio
async def test_history_lists_graded_quarters_newest_first(db):
    fed = await _seed(db)
    await ots.current(db, fed, "2026-01-01")
    _events, log = _log()
    await ots.tick(db, await db.get(WorldDB, "w"), "2026-04-01", log)
    await ots.tick(db, await db.get(WorldDB, "w"), "2026-07-01", log)
    view = await ots.view(db, fed, "2026-07-01")
    assert [h["quarter"] for h in view["history"]] == ["2026-Q2", "2026-Q1"]
    assert view["history"][0]["total"] == 3


# -- route ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_promoter_reads_targets_and_outsiders_get_nothing(tmp_path, monkeypatch):
    from agent_service.database import get_db
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'ot.db'}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with sessions() as s:
        for uid in ("u-host", "u-out"):
            s.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        await s.commit()
    who = {"user": "u-host"}

    async def override_db():
        async with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id=who["user"], username=who["user"], role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    r = client.post("/game/new-game", json={
        "world": {"name": "OT", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    fid = r.json()["federation_id"]
    ok = client.get(f"/game/federations/{fid}/owner-targets")
    assert ok.status_code == 200, ok.text
    assert ok.json()["has_board"] is True and len(ok.json()["current"]["targets"]) == 3
    async with sessions() as s:
        assert await s.scalar(select(func.count()).select_from(OwnerTargetDB).filter_by(federation_id=fid)) == 1
    who["user"] = "u-out"
    assert client.get(f"/game/federations/{fid}/owner-targets").status_code == 404
    client.close()
    await engine.dispose()
