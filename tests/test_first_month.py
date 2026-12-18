from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Guided first month: goals, a coach line, nudges, and the path's start and end."""

from datetime import date, timedelta

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import first_month_service as fm
from game_service import scenario_service, show_service
from game_service.world_service import create_world, get_free_agents
from models.game_models import (
    BackstageTalkDB, Base, ContractDB, GameFederationDB, PlayerDB, PressConferenceDB, ShowDB, StorylineDB, UserDB,
)


def _day(d: str, n: int) -> str:
    return (date.fromisoformat(d) + timedelta(days=n)).isoformat()


async def _seed(db, seed=5, scenario=None):
    world = await create_world(db, "First", world_config={"seed": seed})
    fed = (await db.scalars(select(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id))).first()
    fed.is_npc = False
    for uid in ("u-boss", "u-out"):
        if await db.get(UserDB, uid) is None:
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    await db.flush()
    player = PlayerDB(user_id="u-boss", world_id=world.id, player_type="promoter", federation_id=fed.id)
    db.add(player)
    await db.flush()
    if scenario:
        scenario_service.start(world, scenario_service.get(scenario))
        await scenario_service.attach_player(db, world, player)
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


def _goals(v):
    return {g["key"]: g["done"] for g in v["goals"]}


async def test_goals_tick_off_as_the_promoter_plays(db):
    world, fed = await _seed(db)
    assert await fm.view(db, world, fed.id) == {"status": "not_started"}
    assert await fm.ensure(db, world, fed.id) is True and await fm.ensure(db, world, fed.id) is False
    v = await fm.view(db, world, fed.id)
    assert v["status"] == "active" and v["day"] == 1 and not any(_goals(v).values())
    assert v["coach"]["screen"] == "shows" and "booking" in v["coach"]["text"]

    show = await show_service.create_show(db, world.id, fed.id, "Week One", game_date=_day(world.current_game_date, 3))
    assert _goals(await fm.view(db, world, fed.id))["book_show"] is True
    assert (await fm.view(db, world, fed.id))["coach"]["text"].startswith("Fill the card")
    show.is_completed = True
    newcomer = (await get_free_agents(db, world.id))[0]
    db.add(ContractDB(world_id=world.id, wrestler_id=newcomer.id, federation_id=fed.id, status="active",
                      start_date=world.current_game_date))
    db.add(StorylineDB(world_id=world.id, federation_id=fed.id, name="Grudge"))
    db.add(BackstageTalkDB(world_id=world.id, federation_id=fed.id, wrestler_id=newcomer.id,
                           talk_date=world.current_game_date, approach="listen", reply="Thanks.", outcome="calmer"))
    await db.flush()
    v = await fm.view(db, world, fed.id)
    assert all(_goals(v).values()) and v["status"] == "done" and v["coach"] is None


async def test_the_path_ends_after_thirty_days_and_can_be_dismissed(db):
    world, fed = await _seed(db)
    await fm.ensure(db, world, fed.id)
    world.current_game_date = _day(world.current_game_date, fm.DAYS - 1)
    assert (await fm.view(db, world, fed.id))["status"] == "active"
    world.current_game_date = _day(world.current_game_date, 1)
    assert (await fm.view(db, world, fed.id))["status"] == "done"

    world2, fed2 = await _seed(db, seed=6)
    await fm.ensure(db, world2, fed2.id)
    fm.dismiss(world2, fed2.id)
    assert (await fm.view(db, world2, fed2.id))["status"] == "dismissed"
    with pytest.raises(ValueError, match="already over"):
        fm.dismiss(world2, fed2.id)


async def test_a_promotion_that_has_run_shows_skips_it(db):
    world, fed = await _seed(db)
    for i in range(fm.VETERAN_SHOWS):
        db.add(ShowDB(world_id=world.id, federation_id=fed.id, name=f"Old {i}", game_date=world.current_game_date,
                      is_completed=True))
    await db.flush()
    await fm.ensure(db, world, fed.id)
    assert (await fm.view(db, world, fed.id))["status"] == "skipped"


async def test_nudges_point_at_what_matters_now(db):
    world, fed = await _seed(db)
    await fm.ensure(db, world, fed.id)
    today = world.current_game_date
    contract = (await db.scalars(select(ContractDB).filter_by(federation_id=fed.id, status="active"))).first()
    contract.end_date = _day(today, 10)
    await db.flush()
    v = await fm.view(db, world, fed.id)
    assert any(n["key"] == "renewal" for n in v["nudges"])
    assert v["coach"]["screen"] == "talent" and contract.end_date in v["coach"]["text"]  # urgent beats goals

    show = ShowDB(world_id=world.id, federation_id=fed.id, name="Spring Slam", show_type="ppv", game_date=today,
                  is_completed=True)
    db.add(show)
    await db.flush()
    db.add(PressConferenceDB(world_id=world.id, federation_id=fed.id, show_id=show.id, game_date=today,
                             expires_date=_day(today, 3), status="open", questions=[], answers={}, effects=[]))
    await db.flush()
    v = await fm.view(db, world, fed.id)
    assert v["nudges"][0]["key"] == "press" and v["coach"]["screen"] == "news"


async def test_a_scenario_goal_shows_alongside(db):
    world, fed = await _seed(db, scenario="profit_year")
    await fm.ensure(db, world, fed.id)
    v = await fm.view(db, world, fed.id)
    assert v["scenario"]["goal"] == "Have $60,000 in the bank"


@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "first.db"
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
        yield client, tokens, wid
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


def test_routes_round_trip(api):
    client, tokens, wid = api
    base = f"/game/worlds/{wid}/first-month"
    assert client.get(base, headers=tokens["out"]).status_code == 404
    v = client.get(base, headers=tokens["boss"]).json()
    assert v["status"] == "active" and len(v["goals"]) == 5
    assert client.get(base, headers=tokens["boss"]).json()["started"] == v["started"]
    assert client.post(f"{base}/dismiss", headers=tokens["out"]).status_code == 404
    assert client.post(f"{base}/dismiss", headers=tokens["boss"]).json()["status"] == "dismissed"
    r = client.post(f"{base}/dismiss", headers=tokens["boss"])
    assert r.status_code == 409 and "already over" in r.json()["message"]
