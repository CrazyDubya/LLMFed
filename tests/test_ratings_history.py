"""Ratings history and its trend line."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import ratings_history_service as rh
from models.game_models import Base, GameFederationDB, ShowDB, WorldDB


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _seed(db, ratings):
    db.add(WorldDB(id="w", name="W"))
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for i, tv in enumerate(ratings):
        db.add(ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"S{i}", game_date=f"2026-01-{i + 10:02d}",
                      is_completed=True, tv_rating=tv, overall_rating=3.0,
                      quarter_hours=[{"viewers": 1000 + i}, {"viewers": 2000 + i}]))
    db.add(ShowDB(id="house", world_id="w", federation_id="f", name="House", game_date="2026-01-05", is_completed=True))
    db.add(ShowDB(id="next", world_id="w", federation_id="f", name="Next", game_date="2026-03-01", tv_rating=9.9))
    db.flush()
    return db.get(GameFederationDB, "f")


def test_points_oldest_first_with_viewers_and_only_rated_played_shows(db):
    fed = _seed(db, [2.0, 2.5, 3.0])
    view = rh.history(db, fed)
    assert [p["show_id"] for p in view["points"]] == ["s0", "s1", "s2"]
    assert view["points"][0]["viewers"] == 1500
    assert view["trend"] == {"per_show": 0.5, "direction": "rising"}


@pytest.mark.parametrize("ratings,direction", [([3.0, 2.5, 2.0], "falling"), ([3.0, 3.01, 3.0], "flat")])
def test_trend_direction(db, ratings, direction):
    assert rh.history(db, _seed(db, ratings))["trend"]["direction"] == direction


def test_no_trend_under_three_shows_and_limit_keeps_the_latest(db):
    fed = _seed(db, [2.0, 3.0, 4.0, 5.0])
    assert rh.history(db, fed, limit=2)["trend"] is None
    assert [p["show_id"] for p in rh.history(db, fed, limit=2)["points"]] == ["s2", "s3"]
