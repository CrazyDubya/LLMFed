from tests.conftest import make_test_async_engine
from sqlalchemy.pool import NullPool
"""Legends: a new world can start with 10, 20 or 30 years of history already written."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from agent_service.database import get_db
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import history_service
from game_service.world_service import create_world
from models.game_models import (
    Base, ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameNarrativeLogDB, GameWrestlerDB, HallOfFameDB,
    PlayerDB, UserDB, WrestlerMemoryDB, WrestlerRelationshipDB,
)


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


async def _lineages(db, world):
    out = {}
    for t in await db.scalars(select(ChampionshipDB).filter_by(world_id=world.id).order_by(ChampionshipDB.name)):
        rows = list((await db.scalars(select(ChampionshipHistoryDB).filter_by(championship_id=t.id).order_by(ChampionshipHistoryDB.reign_start, ChampionshipHistoryDB.id))).all())
        out[t.name] = [((await db.get(GameWrestlerDB, r.wrestler_id)).name, r.reign_start, r.reign_end) for r in rows]
    return out


async def test_a_world_with_no_history_starts_clean(db):
    w = await create_world(db, "Fresh", world_config={"seed": 4})
    assert "history" not in w.world_config
    assert (await db.scalar(select(func.count()).select_from(ChampionshipHistoryDB)) or 0) == 0
    assert (await db.scalar(select(func.count()).select_from(GameWrestlerDB).filter_by(world_id=w.id, is_active=False)) or 0) == 0
    assert (await history_service.view(db, w))["lineages"] == []


async def test_twenty_years_of_history(db):
    w = await create_world(db, "Old Days", world_config={"seed": 12}, history_years=20)
    summary = w.world_config["history"]
    assert summary["years"] == 20 and summary["from"] == 2006 and summary["legends"] == 40

    legends = list((await db.scalars(select(GameWrestlerDB).filter_by(world_id=w.id, is_active=False))).all())
    assert len(legends) == 40
    assert all(x.retirement_date and x.retirement_date < w.current_game_date for x in legends)

    for t in await db.scalars(select(ChampionshipDB).filter_by(world_id=w.id)):
        rows = list((await db.scalars(select(ChampionshipHistoryDB).filter_by(championship_id=t.id).order_by(ChampionshipHistoryDB.reign_start, ChampionshipHistoryDB.id))).all())
        assert len(rows) >= 20
        for a, b in zip(rows, rows[1:]):
            assert a.reign_end is not None and a.reign_end <= b.reign_start
        # Today's champion is someone working there now, and their reign is still running.
        holder = await db.get(GameWrestlerDB, t.current_holder_id)
        contract = (await db.scalars(select(ContractDB).filter_by(wrestler_id=holder.id, status="active"))).one()
        assert holder.is_active and contract.federation_id == t.federation_id
        assert rows[-1].wrestler_id == holder.id and rows[-1].reign_end is None
        assert t.current_reign_start == rows[-1].reign_start

    hof = list((await db.scalars(select(HallOfFameDB).filter_by(world_id=w.id))).all())
    assert hof and all(h.inducted_date.endswith("-04-01") for h in hof)
    assert all([(await db.get(GameWrestlerDB, h.wrestler_id)).is_hall_of_famer for h in hof])

    feuds = (await db.scalar(select(func.count()).select_from(GameNarrativeLogDB).where(GameNarrativeLogDB.world_id == w.id, GameNarrativeLogDB.description.like("Feud of %"))) or 0)
    assert feuds >= 10
    grudges = (await db.scalar(select(func.count()).select_from(WrestlerRelationshipDB).where(WrestlerRelationshipDB.world_id == w.id, WrestlerRelationshipDB.rivalry_heat >= 45)) or 0)
    assert grudges > 0


async def test_todays_wrestlers_remember_their_past(db):
    w = await create_world(db, "Memories", world_config={"seed": 21}, history_years=30)
    mems = list((await db.scalars(select(WrestlerMemoryDB).filter_by(world_id=w.id, tier=2))).all())
    assert mems
    for m in mems:
        assert (await db.get(GameWrestlerDB, m.wrestler_id)).is_active
        assert m.period_start.endswith("-01-01") and m.period_start < w.current_game_date
    lost = [m for m in mems if m.salient["titles_lost"]]
    assert lost and any("Lost the" in m.summary for m in lost)


async def test_the_same_seed_writes_the_same_past(db):
    a = await create_world(db, "A", world_config={"seed": 77}, history_years=10)
    b = await create_world(db, "B", world_config={"seed": 77}, history_years=10)
    assert a.world_config["history"] == b.world_config["history"]
    assert list((await _lineages(db, a)).values()) == list((await _lineages(db, b)).values())


async def test_history_comes_in_ten_year_steps(db):
    with pytest.raises(ValueError, match="10, 20 or 30"):
        await create_world(db, "Odd", world_config={"seed": 1}, history_years=15)


async def test_a_player_cannot_write_the_history_key_themselves(db):
    w = await create_world(db, "Sneaky", world_config={"seed": 2, "history": {"years": 30}})
    assert "history" not in w.world_config


async def test_the_view_lists_the_past(db):
    w = await create_world(db, "View", world_config={"seed": 8}, history_years=20)
    v = await history_service.view(db, w)
    assert v["summary"]["years"] == 20
    assert v["lineages"] and all(lin["recent"] for lin in v["lineages"])
    assert v["lineages"][0]["recent"][0]["end"] is None
    assert v["legends"] and v["hall_of_fame"] and v["feuds"] and v["veterans"]
    assert len(v["legends"]) <= 15 and len(v["feuds"]) <= 12


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "legends.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}", poolclass=NullPool)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False)
    async with engine.begin() as _conn:
        await _conn.run_sync(Base.metadata.create_all)
    async with sessions() as db:
        for uid in ("u-host", "u-out"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        await db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("host", "out")}

    async def override_db_sync():
        async with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine, expire_on_commit=False)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        await engine.dispose()


async def test_a_new_game_with_history_and_who_can_read_it(api):
    client, tokens, sessions = api
    r = client.post("/game/new-game", headers=tokens["host"], json={
        "world": {"name": "Territory Days", "world_config": {"seed": 3}, "history_years": 10},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid = r.json()["world_id"]
    async with sessions() as db:
        assert (await db.scalar(select(func.count()).select_from(PlayerDB).filter_by(world_id=wid, user_id="u-host")) or 0) == 1

    url = f"/game/worlds/{wid}/history"
    v = client.get(url, headers=tokens["host"])
    assert v.status_code == 200 and v.json()["summary"]["years"] == 10 and v.json()["lineages"]
    assert client.get(url, headers=tokens["out"]).status_code == 404
    assert client.get("/game/worlds/nope/history", headers=tokens["host"]).status_code == 404

    bad = client.post("/game/worlds", headers=tokens["host"], json={"name": "X", "history_years": 31})
    assert bad.status_code == 422
    odd = client.post("/game/worlds", headers=tokens["host"], json={"name": "X", "history_years": 5})
    assert odd.status_code == 400
