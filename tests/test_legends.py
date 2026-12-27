"""Legends: a new world can start with 10, 20 or 30 years of history already written."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker

from agent_service.database import get_db, get_db_sync
from api_gateway.main import app
from api_gateway.security import create_access_token
from game_service import divisions, history_service
from game_service.world_service import create_world
from models.game_models import (
    Base, ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameNarrativeLogDB, GameWrestlerDB, HallOfFameDB,
    PlayerDB, UserDB, WrestlerMemoryDB, WrestlerRelationshipDB,
)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _lineages(db, world):
    out = {}
    for t in db.query(ChampionshipDB).filter_by(world_id=world.id).order_by(ChampionshipDB.name):
        rows = db.query(ChampionshipHistoryDB).filter_by(championship_id=t.id).order_by(
            ChampionshipHistoryDB.reign_start, ChampionshipHistoryDB.id).all()
        out[t.name] = [(db.get(GameWrestlerDB, r.wrestler_id).name, r.reign_start, r.reign_end) for r in rows]
    return out


def test_a_world_with_no_history_starts_clean(db):
    w = create_world(db, "Fresh", world_config={"seed": 4})
    assert "history" not in w.world_config
    assert db.query(ChampionshipHistoryDB).count() == 0
    assert db.query(GameWrestlerDB).filter_by(world_id=w.id, is_active=False).count() == 0
    assert history_service.view(db, w)["lineages"] == []


@pytest.mark.parametrize("seed", [1, 2])
def test_nobody_ever_held_a_title_outside_their_division(db, seed):
    w = create_world(db, "Two divisions", world_config={"seed": seed}, history_years=20)
    titles = db.query(ChampionshipDB).filter_by(world_id=w.id).all()
    assert {t.division for t in titles} >= {"men", "women"}
    for t in titles:
        reigns = db.query(ChampionshipHistoryDB).filter_by(championship_id=t.id).all()
        assert len(reigns) >= 10
        assert all(divisions.fits_title(db.get(GameWrestlerDB, r.wrestler_id), t) for r in reigns)
        if t.current_holder_id:
            assert divisions.fits_title(db.get(GameWrestlerDB, t.current_holder_id), t)


def test_twenty_years_of_history(db):
    w = create_world(db, "Old Days", world_config={"seed": 12}, history_years=20)
    summary = w.world_config["history"]
    assert summary["years"] == 20 and summary["from"] == 2006 and summary["legends"] == 40

    legends = db.query(GameWrestlerDB).filter_by(world_id=w.id, is_active=False).all()
    assert len(legends) == 40
    assert all(x.retirement_date and x.retirement_date < w.current_game_date for x in legends)

    for t in db.query(ChampionshipDB).filter_by(world_id=w.id):
        rows = db.query(ChampionshipHistoryDB).filter_by(championship_id=t.id).order_by(
            ChampionshipHistoryDB.reign_start, ChampionshipHistoryDB.id).all()
        assert len(rows) >= 20
        for a, b in zip(rows, rows[1:]):
            assert a.reign_end is not None and a.reign_end <= b.reign_start
        # Today's champion is someone working there now, and their reign is still running.
        holder = db.get(GameWrestlerDB, t.current_holder_id)
        contract = db.query(ContractDB).filter_by(wrestler_id=holder.id, status="active").one()
        assert holder.is_active and contract.federation_id == t.federation_id
        assert rows[-1].wrestler_id == holder.id and rows[-1].reign_end is None
        assert t.current_reign_start == rows[-1].reign_start

    hof = db.query(HallOfFameDB).filter_by(world_id=w.id).all()
    assert hof and all(h.inducted_date.endswith("-04-01") for h in hof)
    assert all(db.get(GameWrestlerDB, h.wrestler_id).is_hall_of_famer for h in hof)

    feuds = db.query(GameNarrativeLogDB).filter(GameNarrativeLogDB.world_id == w.id,
                                                GameNarrativeLogDB.description.like("Feud of %")).count()
    assert feuds >= 10
    grudges = db.query(WrestlerRelationshipDB).filter(WrestlerRelationshipDB.world_id == w.id,
                                                     WrestlerRelationshipDB.rivalry_heat >= 45).count()
    assert grudges > 0


def test_todays_wrestlers_remember_their_past(db):
    w = create_world(db, "Memories", world_config={"seed": 21}, history_years=30)
    mems = db.query(WrestlerMemoryDB).filter_by(world_id=w.id, tier=2).all()
    assert mems
    for m in mems:
        assert db.get(GameWrestlerDB, m.wrestler_id).is_active
        assert m.period_start.endswith("-01-01") and m.period_start < w.current_game_date
    lost = [m for m in mems if m.salient["titles_lost"]]
    assert lost and any("Lost the" in m.summary for m in lost)


def test_the_same_seed_writes_the_same_past(db):
    a = create_world(db, "A", world_config={"seed": 77}, history_years=10)
    b = create_world(db, "B", world_config={"seed": 77}, history_years=10)
    assert a.world_config["history"] == b.world_config["history"]
    assert list(_lineages(db, a).values()) == list(_lineages(db, b).values())


def test_history_comes_in_ten_year_steps(db):
    with pytest.raises(ValueError, match="10, 20 or 30"):
        create_world(db, "Odd", world_config={"seed": 1}, history_years=15)


def test_a_player_cannot_write_the_history_key_themselves(db):
    w = create_world(db, "Sneaky", world_config={"seed": 2, "history": {"years": 30}})
    assert "history" not in w.world_config


def test_the_view_lists_the_past(db):
    w = create_world(db, "View", world_config={"seed": 8}, history_years=20)
    v = history_service.view(db, w)
    assert v["summary"]["years"] == 20
    assert v["lineages"] and all(lin["recent"] for lin in v["lineages"])
    assert v["lineages"][0]["recent"][0]["end"] is None
    assert v["legends"] and v["hall_of_fame"] and v["feuds"] and v["veterans"]
    assert len(v["legends"]) <= 15 and len(v["feuds"]) <= 12


# -- routes -----------------------------------------------------------------

@pytest_asyncio.fixture
async def api(tmp_path, monkeypatch):
    db_path = tmp_path / "legends.db"
    engine = create_engine(f"sqlite:///{db_path}")
    auth_engine = create_async_engine(f"sqlite+aiosqlite:///{db_path}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as db:
        for uid in ("u-host", "u-out"):
            db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        db.commit()
    tokens = {n: {"Authorization": f"Bearer {create_access_token({'sub': f'u-{n}'})}"} for n in ("host", "out")}

    def override_db_sync():
        with sessions() as db:
            yield db

    async def override_db():
        async with async_sessionmaker(bind=auth_engine)() as db:
            yield db

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_db, override_db)
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    try:
        yield client, tokens, sessions
    finally:
        client.close()
        await auth_engine.dispose()
        engine.dispose()


def test_a_new_game_with_history_and_who_can_read_it(api):
    client, tokens, sessions = api
    r = client.post("/game/new-game", headers=tokens["host"], json={
        "world": {"name": "Territory Days", "world_config": {"seed": 3}, "history_years": 10},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid = r.json()["world_id"]
    with sessions() as db:
        assert db.query(PlayerDB).filter_by(world_id=wid, user_id="u-host").count() == 1

    url = f"/game/worlds/{wid}/history"
    v = client.get(url, headers=tokens["host"])
    assert v.status_code == 200 and v.json()["summary"]["years"] == 10 and v.json()["lineages"]
    assert client.get(url, headers=tokens["out"]).status_code == 404
    assert client.get("/game/worlds/nope/history", headers=tokens["host"]).status_code == 404

    bad = client.post("/game/worlds", headers=tokens["host"], json={"name": "X", "history_years": 31})
    assert bad.status_code == 422
    odd = client.post("/game/worlds", headers=tokens["host"], json={"name": "X", "history_years": 5})
    assert odd.status_code == 400
