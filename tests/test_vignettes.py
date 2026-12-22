"""Debut vignettes: build anticipation for a new signing before their first match."""

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from game_service import vignette_service as vs
from models.game_models import (
    Base, ContractDB, DebutVignetteDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, WorldDB,
)


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


async def _seed(db, npc=False):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-06-01"))
    fed = GameFederationDB(id="f", world_id="w", name="Night Fight", is_npc=npc)
    db.add(fed)
    for wid in ("rookie", "vet", "other"):
        db.add(GameWrestlerDB(id=wid, world_id="w", name=wid.title(), popularity=40, morale=70))
        db.add(ContractDB(world_id="w", federation_id="f", wrestler_id=wid, start_date="2026-01-01"))
    await db.flush()
    return fed


_n = {"i": 0}


async def _show(db, day, rating=3.0, wrestlers=(), show_type="weekly", name=None):
    _n["i"] += 1
    i = _n["i"]
    show = ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=name or f"Show {i}", game_date=day,
                  show_type=show_type, is_completed=True, overall_rating=rating)
    db.add(show)
    await db.flush()
    segs = []
    if wrestlers:
        m = MatchDB(id=f"m{i}", world_id="w", is_completed=True, winner_id=wrestlers[0])
        db.add(m)
        await db.flush()
        seg = ShowSegmentDB(show_id=show.id, match_id=m.id, position=1, segment_type="match")
        db.add(seg)
        for w in wrestlers:
            db.add(MatchParticipantDB(match_id=m.id, wrestler_id=w, role="competitor", is_winner=w == wrestlers[0]))
        await db.flush()
        segs.append(seg)
    return show, segs


def _events():
    out = []
    return out, lambda kind, text, who, importance: out.append((kind, text))


@pytest.mark.asyncio
async def test_each_televised_show_airs_a_vignette_that_builds_anticipation(db):
    fed = await _seed(db)
    row = await vs.start(db, fed, await db.get(GameWrestlerDB, "rookie"), 3, "2026-06-01")
    show, segs = await _show(db, "2026-06-02", rating=3.5)
    await vs.on_show(db, show, fed, segs)
    assert row.aired == 1 and row.anticipation == 15 + 7
    show, segs = await _show(db, "2026-06-09", rating=2.0)
    await vs.on_show(db, show, fed, segs)
    assert row.aired == 2 and row.anticipation == 22 + 19
    assert [e["note"] for e in row.log] == ["aired", "aired"]


@pytest.mark.asyncio
async def test_house_shows_air_nothing(db):
    fed = await _seed(db)
    row = await vs.start(db, fed, await db.get(GameWrestlerDB, "rookie"), 3, "2026-06-01")
    show, segs = await _show(db, "2026-06-02", show_type="house_show")
    await vs.on_show(db, show, fed, segs)
    assert row.aired == 0 and row.anticipation == 0


@pytest.mark.asyncio
async def test_a_tease_that_drags_loses_the_crowd(db):
    fed = await _seed(db)
    row = await vs.start(db, fed, await db.get(GameWrestlerDB, "rookie"), 1, "2026-06-01")
    for day in ("2026-06-02", "2026-06-09", "2026-06-16"):
        show, segs = await _show(db, day, rating=0.0)
        await vs.on_show(db, show, fed, segs)
    assert row.anticipation == 15 - 5 - 5 and row.log[-1]["note"] == "overdue"
    assert (await vs.serialize(db, row))["overdue"] is True


@pytest.mark.asyncio
async def test_the_debut_cashes_in_the_anticipation(db):
    fed = await _seed(db)
    rookie = await db.get(GameWrestlerDB, "rookie")
    row = await vs.start(db, fed, rookie, 4, "2026-06-01")
    for day in ("2026-06-02", "2026-06-09", "2026-06-16"):
        show, segs = await _show(db, day, rating=5.0)
        await vs.on_show(db, show, fed, segs)
    assert row.anticipation == 75
    events, log = _events()
    show, segs = await _show(db, "2026-06-23", wrestlers=("rookie", "vet"), name="Debut Night")
    lines = await vs.on_show(db, show, fed, segs, log)
    assert row.status == "debuted" and row.ended_on == "2026-06-23" and row.pop_gain == 9
    assert rookie.popularity == 49 and rookie.morale == 75
    assert lines == ["Rookie debuted on Debut Night after 3 vignettes, and the crowd was ready (+9 popularity)."]
    assert events[0][0] == "debut"


@pytest.mark.asyncio
async def test_a_debut_without_vignettes_gets_nothing_extra(db):
    fed = await _seed(db)
    rookie = await db.get(GameWrestlerDB, "rookie")
    row = await vs.start(db, fed, rookie, 2, "2026-06-01")
    show, segs = await _show(db, "2026-06-02", wrestlers=("rookie", "vet"))
    await vs.on_show(db, show, fed, segs)
    assert row.status == "debuted" and row.pop_gain == 0 and rookie.popularity == 40


def test_popularity_gain_is_capped():
    assert vs.debut_pop(100) == vs.MAX_POP and vs.debut_pop(7) == 0


@pytest.mark.asyncio
async def test_only_new_faces_on_the_roster_get_vignettes(db):
    fed = await _seed(db)
    await _show(db, "2026-05-01", wrestlers=("vet", "other"))
    with pytest.raises(vs.VignetteError, match="already wrestled"):
        await vs.start(db, fed, await db.get(GameWrestlerDB, "vet"), 2, "2026-06-01")
    db.add(GameWrestlerDB(id="free", world_id="w", name="Free Agent"))
    await db.flush()
    with pytest.raises(vs.VignetteError, match="isn't on your roster"):
        await vs.start(db, fed, await db.get(GameWrestlerDB, "free"), 2, "2026-06-01")
    with pytest.raises(vs.VignetteError, match="1 to 6 weeks"):
        await vs.start(db, fed, await db.get(GameWrestlerDB, "rookie"), 9, "2026-06-01")
    await vs.start(db, fed, await db.get(GameWrestlerDB, "rookie"), 2, "2026-06-01")
    with pytest.raises(vs.VignetteError, match="already running"):
        await vs.start(db, fed, await db.get(GameWrestlerDB, "rookie"), 2, "2026-06-01")
    listing = await vs.listing(db, fed)
    assert [e["name"] for e in listing["eligible"]] == []  # rookie is running; vet and other have wrestled


@pytest.mark.asyncio
async def test_a_run_can_be_called_off(db):
    fed = await _seed(db)
    row = await vs.start(db, fed, await db.get(GameWrestlerDB, "rookie"), 2, "2026-06-01")
    vs.cancel(db, row, "2026-06-03")
    assert row.status == "canceled"
    with pytest.raises(vs.VignetteError):
        vs.cancel(db, row, "2026-06-04")
    show, segs = await _show(db, "2026-06-05")
    await vs.on_show(db, show, fed, segs)
    assert row.aired == 0


@pytest.mark.asyncio
async def test_ai_promotions_run_no_vignettes(db):
    fed = await _seed(db, npc=True)
    db.add(DebutVignetteDB(world_id="w", federation_id="f", wrestler_id="rookie", started_on="2026-06-01", weeks=2))
    await db.flush()
    show, segs = await _show(db, "2026-06-02")
    assert await vs.on_show(db, show, fed, segs) == []
    assert (await vs.listing(db, fed))["eligible"] == []


def test_the_show_runs_the_vignettes():
    # finish_show calls on_show between draw ratings and the news.
    import inspect
    from game_service import show_simulation_service
    assert "vignette_service.on_show" in inspect.getsource(show_simulation_service._finish_show)


# -- routes -----------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_promoter_starts_lists_and_calls_off_vignettes(tmp_path, monkeypatch):
    from agent_service.database import get_db
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'vg.db'}",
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
        "world": {"name": "VG", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    fid, wid = r.json()["federation_id"], r.json()["world_id"]
    async with sessions() as s:  # a player's promotion starts with an empty roster: sign someone
        s.add(GameWrestlerDB(id="signing", world_id=wid, name="New Signing"))
        s.add(ContractDB(world_id=wid, federation_id=fid, wrestler_id="signing", start_date="2026-01-01"))
        await s.commit()
    listing = client.get(f"/game/federations/{fid}/vignettes")
    assert listing.status_code == 200, listing.text
    eligible = listing.json()["eligible"]
    assert eligible == [{"wrestler_id": "signing", "name": "New Signing"}]
    started = client.post(f"/game/federations/{fid}/vignettes",
                          json={"wrestler_id": eligible[0]["wrestler_id"], "weeks": 2})
    assert started.status_code == 201, started.text
    again = client.post(f"/game/federations/{fid}/vignettes",
                        json={"wrestler_id": eligible[0]["wrestler_id"], "weeks": 2})
    assert again.status_code == 409
    who["user"] = "u-out"
    assert client.get(f"/game/federations/{fid}/vignettes").status_code == 404
    assert client.delete(f"/game/vignettes/{started.json()['id']}").status_code in (403, 404)
    who["user"] = "u-host"
    off = client.delete(f"/game/vignettes/{started.json()['id']}")
    assert off.status_code == 200 and off.json()["status"] == "canceled"
    client.close()
    await engine.dispose()
