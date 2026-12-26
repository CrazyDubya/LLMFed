"""The booker bake-off: same promotion, same quarter, private copies."""

import pytest

from game_service import bake_off_service as bake_off
from game_service.world_service import create_world
from models.game_models import (
    BookingVisionDB, GameFederationDB, PlayerDB, ShowDB, UserDB, WorldDB, WorldStateDB,
)


@pytest.fixture
def world(small_api):
    db = small_api.small.db
    world = create_world(db, "Bake", world_config={"seed": 5})
    fed = db.query(GameFederationDB).filter_by(world_id=world.id).order_by(GameFederationDB.id).first()
    fed.is_npc = False
    for uid in ("boss", "other"):
        db.add(UserDB(id=uid, username=uid, email=f"{uid}@example.test", password_hash="x"))
    db.flush()
    db.add(PlayerDB(user_id="boss", world_id=world.id, player_type="promoter", federation_id=fed.id, is_active=True))
    db.commit()
    return db, world, fed


def test_two_bookers_play_the_same_weeks_and_the_real_world_stays_put(world, monkeypatch):
    db, w, fed = world
    vision = db.query(BookingVisionDB).filter_by(federation_id=fed.id).one().id
    shows = db.query(ShowDB).count()
    job = bake_off.start(db, w, fed, ["workrate", "hardcore"], days=14)
    with pytest.raises(bake_off.BakeOffError, match="already running"):
        bake_off.start(db, w, fed)
    assert job.finished.wait(120) and job.status == "done" and job.days_done == 28
    db.expire_all()
    result = bake_off.view(db, fed)["result"]
    assert result["weeks"] == 2 and {r["booker"] for r in result["rows"]} == {"workrate", "hardcore"}
    assert all(r["shows"] > 0 and r["fans"] > 0 and r["best_match"] for r in result["rows"])
    assert db.query(WorldDB).filter_by(name="Bake").one().current_game_date == w.current_game_date == result["started_on"]
    assert db.query(ShowDB).count() == shows and fed.is_npc is False
    assert db.query(BookingVisionDB).filter_by(federation_id=fed.id).one().id == vision


def test_it_can_be_stopped_and_leaves_no_result(world):
    db, w, fed = world
    job = bake_off.start(db, w, fed, days=300)
    bake_off.stop(fed.id)
    assert job.finished.wait(60) and job.status == "stopped"
    assert db.query(WorldStateDB).filter_by(key=f"bake_off:{fed.id}").count() == 0
    with pytest.raises(bake_off.BakeOffError, match="No bake-off"):
        bake_off.stop(fed.id)


def test_points_go_to_whoever_beats_the_most():
    def row(booker, rating, fans, money):
        return {"booker": booker, "rating": rating, "fans": fans, "money": money, "prestige": 0, "popularity": 0}

    rows = bake_off.rank([row("workrate", 3.0, 10, 5), row("storyline", 3.5, 20, 5), row("hardcore", 2.0, 30, 5)])
    assert [(r["booker"], r["points"], r["best_at"]) for r in rows] == [
        ("storyline", 3, ["rating"]), ("hardcore", 2, ["fans"]), ("workrate", 1, [])]


def test_only_the_promoter_can_start_one(small_api, world, monkeypatch):
    db, w, fed = world
    monkeypatch.setattr(bake_off, "DAYS", 1)
    url = f"/federations/{fed.id}/bake-off"
    small_api.as_user("other").post(url, {}, 403)
    small_api.as_user("boss").post(url, {"bookers": ["workrate"]}, 409)
    assert small_api.post(url, {"bookers": ["workrate", "storyline"]}, 202)["job"]["days_total"] == 2
    assert bake_off.current(fed.id).finished.wait(60)
    db.expire_all()
    assert len(small_api.get(url)["result"]["rows"]) == 2
