"""Celebrity guests: mainstream pull, a fee, and the risk of trouble on air."""

import random

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import celebrity_service as cs
from models.game_models import Base, CelebrityAppearanceDB, GameFederationDB, ShowDB, WorldDB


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


def _seed(db, npc=False):
    db.add(WorldDB(id="w", name="W", current_game_date="2026-06-01"))
    fed = GameFederationDB(id="f", world_id="w", name="Night Fight", is_npc=npc, weekly_revenue=0.0)
    db.add(fed)
    db.flush()
    return fed


def _show(db, sid, day="2026-06-02", show_type="weekly", completed=False, **numbers):
    show = ShowDB(id=sid, world_id="w", federation_id="f", name=f"Show {sid}", game_date=day, show_type=show_type,
                  capacity=5000, is_completed=completed, **numbers)
    db.add(show)
    db.flush()
    return show


def _played(show, attendance=3000, tv=2.0, buys=None, rating=3.0):
    show.attendance, show.gate_revenue, show.tv_rating = attendance, attendance * 40.0, tv
    show.ppv_buys, show.overall_rating = buys, rating


def test_ringside_brings_people_viewers_and_a_bill(db):
    fed = _seed(db)
    show = _show(db, "s1")
    cs.book(db, show, "jade_okafor", "ringside")  # fame 4, fee 30,000
    _played(show)
    out = cs.apply_to_show(db, show, fed, 40.0)
    assert show.attendance == 3000 + 400 and out["attendance_added"] == 400
    assert show.gate_revenue == 120_000 + 16_000 and out["gate_added"] == 16_000
    assert show.tv_rating == round(2.0 * 1.12, 2) and show.overall_rating == 3.0
    assert fed.weekly_revenue == 16_000 - 30_000
    row = db.query(CelebrityAppearanceDB).one()
    assert row.status == "appeared" and row.outcome["line"].startswith("Jade Okafor (late-night talk show host)")


def test_attendance_never_passes_capacity(db):
    fed = _seed(db)
    show = _show(db, "s1")
    cs.book(db, show, "dex_harlow", "involved")
    _played(show, attendance=4900)
    cs.apply_to_show(db, show, fed, 40.0)
    assert show.attendance == 5000


def test_a_ppv_gets_more_buys(db):
    fed = _seed(db)
    show = _show(db, "s1", show_type="ppv")
    cs.book(db, show, "sunny_park", "ringside")  # fame 2
    _played(show, tv=None, buys=10_000)
    out = cs.apply_to_show(db, show, fed, 40.0)
    assert show.ppv_buys == 10_800 and out["buys_added"] == 800
    assert fed.weekly_revenue == pytest.approx(out["gate_added"] + 800 * 49.99 - 6_000)


def test_involvement_doubles_the_pull_but_costs_stars_unless_an_athlete(db, monkeypatch):
    monkeypatch.setattr(cs, "_botched", lambda show_id, risk: False)
    fed = _seed(db)
    show = _show(db, "s1")
    cs.book(db, show, "rocco_pinetti", "involved")  # fame 3, not an athlete
    _played(show)
    out = cs.apply_to_show(db, show, fed, 40.0)
    assert out["attendance_added"] == 600 and show.overall_rating == 2.9 and out["rating_change"] == -0.15
    show2 = _show(db, "s2", day="2026-06-20")
    cs.book(db, show2, "viktor_lanz", "involved")  # athlete
    _played(show2)
    cs.apply_to_show(db, show2, fed, 40.0)
    assert show2.overall_rating == 3.0


def test_an_involvement_can_go_wrong_on_air(db, monkeypatch):
    monkeypatch.setattr(cs, "_botched", lambda show_id, risk: True)
    fed = _seed(db)
    show = _show(db, "s1")
    cs.book(db, show, "brick_duvall", "involved")  # athlete: no dislike, but a botch still costs
    _played(show)
    out = cs.apply_to_show(db, show, fed, 40.0)
    assert out["botched"] is True and show.overall_rating == 2.7 and "went wrong" in out["line"]


def test_the_botch_roll_is_seeded_and_leaves_the_world_stream_alone():
    random.seed(99)
    expected = random.random()
    random.seed(99)
    first = cs._botched("show-x", 0.5)
    assert random.random() == expected
    assert cs._botched("show-x", 0.5) == first


def test_overused_celebrities_pull_half(db, monkeypatch):
    monkeypatch.setattr(cs, "_botched", lambda show_id, risk: False)
    fed = _seed(db)
    earlier = _show(db, "s0", day="2026-05-26", completed=True)
    db.add(CelebrityAppearanceDB(world_id="w", federation_id="f", show_id=earlier.id, celebrity="tess_monroe",
                                 role="ringside", fee=8000, status="appeared"))
    show = _show(db, "s1")
    assert cs.options(db, show)["fatigued"] is True
    cs.book(db, show, "jade_okafor", "ringside")
    _played(show)
    out = cs.apply_to_show(db, show, fed, 40.0)
    assert out["fatigued"] is True and out["attendance_added"] == 200 and "seen a lot of celebrities" in out["line"]


def test_one_celebrity_per_show_and_only_on_shows_still_to_come(db):
    _seed(db)
    show = _show(db, "s1")
    with pytest.raises(cs.CelebrityError, match="isn't available"):
        cs.book(db, show, "a_real_person", "ringside")
    with pytest.raises(cs.CelebrityError):
        cs.book(db, show, "mina_vale", "on_the_mic")
    cs.book(db, show, "mina_vale", "ringside")
    with pytest.raises(cs.CelebrityError, match="already has a celebrity"):
        cs.book(db, show, "tess_monroe", "ringside")
    done = _show(db, "s2", completed=True)
    with pytest.raises(cs.CelebrityError, match="over"):
        cs.book(db, done, "tess_monroe", "ringside")


def test_calling_off_means_no_appearance_and_no_fee(db):
    fed = _seed(db)
    show = _show(db, "s1")
    cs.book(db, show, "mina_vale", "ringside")
    cs.cancel(db, show)
    _played(show)
    assert cs.apply_to_show(db, show, fed, 40.0) is None and fed.weekly_revenue == 0.0
    with pytest.raises(cs.CelebrityError):
        cs.cancel(db, show)
    assert cs.book(db, show, "tess_monroe", "ringside")  # a new booking after calling off


def test_ai_shows_skip_celebrities(db):
    fed = _seed(db, npc=True)
    show = _show(db, "s1")
    _played(show)
    assert cs.apply_to_show(db, show, fed, 40.0) is None


def test_the_pool_is_sorted_by_fame(db):
    _seed(db)
    pool = cs.options(db, _show(db, "s1"))["pool"]
    assert [p["fame"] for p in pool] == sorted((p["fame"] for p in pool), reverse=True)
    assert {r["key"] for r in cs.options(db, _show(db, "s2"))["roles"]} == {"ringside", "involved", "wrestles"}


def test_the_show_settles_the_celebrity(db):
    import inspect
    from game_service import show_simulation_service
    assert "celebrity_service.apply_to_show" in inspect.getsource(show_simulation_service._finish_show)


# -- routes -----------------------------------------------------------------

def test_the_promoter_books_and_calls_off_a_celebrity(tmp_path, monkeypatch):
    from agent_service.database import get_db_sync
    from api_gateway.main import app
    from api_gateway.security import TokenData, get_current_user
    from models.game_models import UserDB

    engine = create_engine(f"sqlite:///{tmp_path / 'cel.db'}")
    sessions = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)
    with sessions() as s:
        for uid in ("u-host", "u-out"):
            s.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
        s.commit()
    who = {"user": "u-host"}

    def override_db_sync():
        with sessions() as s:
            yield s

    monkeypatch.setitem(app.dependency_overrides, get_db_sync, override_db_sync)
    monkeypatch.setitem(app.dependency_overrides, get_current_user,
                        lambda: TokenData(user_id=who["user"], username=who["user"], role="player"))
    client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
    r = client.post("/game/new-game", json={
        "world": {"name": "Cel", "world_config": {"seed": 4}, "history_years": 0},
        "player": {"player_type": "promoter", "federation_name": "Night Fight"}})
    assert r.status_code == 201, r.text
    wid, fid = r.json()["world_id"], r.json()["federation_id"]
    with sessions() as s:
        show = ShowDB(world_id=wid, federation_id=fid, name="Big Night", game_date="2026-12-01")
        s.add(show)
        s.commit()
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
    client.close()
    engine.dispose()
