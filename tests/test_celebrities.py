"""Celebrity guests: mainstream pull, a fee, and the risk of trouble on air."""

import random

import pytest
import pytest_asyncio
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from game_service import celebrity_service as cs
from models.game_models import Base, CelebrityAppearanceDB, GameFederationDB, ShowDB, WorldDB


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with sessions() as session:
        yield session
    await engine.dispose()


async def _seed(db, npc=False):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-06-01"))
    fed = GameFederationDB(id="f", world_id="w", name="Night Fight", is_npc=npc, weekly_revenue=0.0)
    db.add(fed)
    await db.flush()
    return fed


async def _show(db, sid, day="2026-06-02", show_type="weekly", completed=False, **numbers):
    show = ShowDB(id=sid, world_id="w", federation_id="f", name=f"Show {sid}", game_date=day, show_type=show_type,
                  capacity=5000, is_completed=completed, **numbers)
    db.add(show)
    await db.flush()
    return show


def _played(show, attendance=3000, tv=2.0, buys=None, rating=3.0):
    show.attendance, show.gate_revenue, show.tv_rating = attendance, attendance * 40.0, tv
    show.ppv_buys, show.overall_rating = buys, rating


async def test_ringside_brings_people_viewers_and_a_bill(db):
    fed = await _seed(db)
    show = await _show(db, "s1")
    await cs.book(db, show, "jade_okafor", "ringside")  # fame 4, fee 30,000
    _played(show)
    out = await cs.apply_to_show(db, show, fed, 40.0)
    assert show.attendance == 3000 + 400 and out["attendance_added"] == 400
    assert show.gate_revenue == 120_000 + 16_000 and out["gate_added"] == 16_000
    assert show.tv_rating == round(2.0 * 1.12, 2) and show.overall_rating == 3.0
    assert fed.weekly_revenue == 16_000 - 30_000
    row = (await db.scalars(select(CelebrityAppearanceDB))).one()
    assert row.status == "appeared" and row.outcome["line"].startswith("Jade Okafor (late-night talk show host)")


async def test_attendance_never_passes_capacity(db):
    fed = await _seed(db)
    show = await _show(db, "s1")
    await cs.book(db, show, "dex_harlow", "involved")
    _played(show, attendance=4900)
    await cs.apply_to_show(db, show, fed, 40.0)
    assert show.attendance == 5000


async def test_a_ppv_gets_more_buys(db):
    fed = await _seed(db)
    show = await _show(db, "s1", show_type="ppv")
    await cs.book(db, show, "sunny_park", "ringside")  # fame 2
    _played(show, tv=None, buys=10_000)
    out = await cs.apply_to_show(db, show, fed, 40.0)
    assert show.ppv_buys == 10_800 and out["buys_added"] == 800
    assert fed.weekly_revenue == pytest.approx(out["gate_added"] + 800 * 49.99 - 6_000)


async def test_involvement_doubles_the_pull_but_costs_stars_unless_an_athlete(db, monkeypatch):
    monkeypatch.setattr(cs, "_botched", lambda show_id, risk: False)
    fed = await _seed(db)
    show = await _show(db, "s1")
    await cs.book(db, show, "rocco_pinetti", "involved")  # fame 3, not an athlete
    _played(show)
    out = await cs.apply_to_show(db, show, fed, 40.0)
    assert out["attendance_added"] == 600 and show.overall_rating == 2.9 and out["rating_change"] == -0.15
    show2 = await _show(db, "s2", day="2026-06-20")
    await cs.book(db, show2, "viktor_lanz", "involved")  # athlete
    _played(show2)
    await cs.apply_to_show(db, show2, fed, 40.0)
    assert show2.overall_rating == 3.0


async def test_an_involvement_can_go_wrong_on_air(db, monkeypatch):
    monkeypatch.setattr(cs, "_botched", lambda show_id, risk: True)
    fed = await _seed(db)
    show = await _show(db, "s1")
    await cs.book(db, show, "brick_duvall", "involved")  # athlete: no dislike, but a botch still costs
    _played(show)
    out = await cs.apply_to_show(db, show, fed, 40.0)
    assert out["botched"] is True and show.overall_rating == 2.7 and "went wrong" in out["line"]


def test_the_botch_roll_is_seeded_and_leaves_the_world_stream_alone():
    random.seed(99)
    expected = random.random()
    random.seed(99)
    first = cs._botched("show-x", 0.5)
    assert random.random() == expected
    assert cs._botched("show-x", 0.5) == first


async def test_overused_celebrities_pull_half(db, monkeypatch):
    monkeypatch.setattr(cs, "_botched", lambda show_id, risk: False)
    fed = await _seed(db)
    earlier = await _show(db, "s0", day="2026-05-26", completed=True)
    db.add(CelebrityAppearanceDB(world_id="w", federation_id="f", show_id=earlier.id, celebrity="tess_monroe",
                                 role="ringside", fee=8000, status="appeared"))
    show = await _show(db, "s1")
    assert (await cs.options(db, show))["fatigued"] is True
    await cs.book(db, show, "jade_okafor", "ringside")
    _played(show)
    out = await cs.apply_to_show(db, show, fed, 40.0)
    assert out["fatigued"] is True and out["attendance_added"] == 200 and "seen a lot of celebrities" in out["line"]


async def test_one_celebrity_per_show_and_only_on_shows_still_to_come(db):
    await _seed(db)
    show = await _show(db, "s1")
    with pytest.raises(cs.CelebrityError, match="isn't available"):
        await cs.book(db, show, "a_real_person", "ringside")
    with pytest.raises(cs.CelebrityError):
        await cs.book(db, show, "mina_vale", "on_the_mic")
    await cs.book(db, show, "mina_vale", "ringside")
    with pytest.raises(cs.CelebrityError, match="already has a celebrity"):
        await cs.book(db, show, "tess_monroe", "ringside")
    done = await _show(db, "s2", completed=True)
    with pytest.raises(cs.CelebrityError, match="over"):
        await cs.book(db, done, "tess_monroe", "ringside")


async def test_calling_off_means_no_appearance_and_no_fee(db):
    fed = await _seed(db)
    show = await _show(db, "s1")
    await cs.book(db, show, "mina_vale", "ringside")
    await cs.cancel(db, show)
    _played(show)
    assert await cs.apply_to_show(db, show, fed, 40.0) is None and fed.weekly_revenue == 0.0
    with pytest.raises(cs.CelebrityError):
        await cs.cancel(db, show)
    assert await cs.book(db, show, "tess_monroe", "ringside")  # a new booking after calling off


async def test_ai_shows_skip_celebrities(db):
    fed = await _seed(db, npc=True)
    show = await _show(db, "s1")
    _played(show)
    assert await cs.apply_to_show(db, show, fed, 40.0) is None


async def test_the_pool_is_sorted_by_fame(db):
    await _seed(db)
    pool = (await cs.options(db, await _show(db, "s1")))["pool"]
    assert [p["fame"] for p in pool] == sorted((p["fame"] for p in pool), reverse=True)
    assert {r["key"] for r in (await cs.options(db, await _show(db, "s2")))["roles"]} == {"ringside", "involved"}


def test_the_show_settles_the_celebrity(db):
    import inspect
    from game_service import show_simulation_service
    assert "celebrity_service.apply_to_show" in inspect.getsource(show_simulation_service._finish_show)


# -- routes -----------------------------------------------------------------

async def test_the_promoter_books_and_calls_off_a_celebrity(tmp_path, monkeypatch):
    from agent_service.database import get_db
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_async_engine(
        f"sqlite+aiosqlite:///{tmp_path / 'cel.db'}",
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
    try:
        r = client.post("/game/new-game", json={
            "world": {"name": "Cel", "world_config": {"seed": 4}, "history_years": 0},
            "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
        assert r.status_code == 201, r.text
        wid, fid = r.json()["world_id"], r.json()["federation_id"]
        async with sessions() as s:
            show = ShowDB(world_id=wid, federation_id=fid, name="Big Night", game_date="2026-12-01")
            s.add(show)
            await s.commit()
            sid = show.id
        opts = client.get(f"/game/shows/{sid}/celebrity")
        assert opts.status_code == 200 and opts.json()["booked"] is None and len(opts.json()["pool"]) == len(cs.POOL)
        booked = client.post(f"/game/shows/{sid}/celebrity", json={"celebrity": "mina_vale", "role": "involved"})
        assert booked.status_code == 201, booked.text
        assert booked.json()["name"] == "Mina Vale" and booked.json()["fee"] == 55_000
        assert client.post(f"/game/shows/{sid}/celebrity", json={"celebrity": "tess_monroe"}).status_code == 409
        who["user"] = "u-out"
        assert client.get(f"/game/shows/{sid}/celebrity").status_code == 404
        assert client.delete(f"/game/shows/{sid}/celebrity").status_code in (403, 404)
        who["user"] = "u-host"
        off = client.delete(f"/game/shows/{sid}/celebrity")
        assert off.status_code == 200 and off.json()["status"] == "canceled"
    finally:
        client.close()
        await engine.dispose()
