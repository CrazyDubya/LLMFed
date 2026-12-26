"""Market saturation: past four shows in a region in 30 days, each one thins the crowd 3%, up to 15%."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import saturation_service as saturation
from game_service import viewership_service as vs
from game_service.world_service import get_venue_markets
from models.game_models import Base, GameFederationDB, ShowDB, WorldDB


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(WorldDB(id="w", name="W", current_game_date="2026-06-01"))
    session.add_all([GameFederationDB(id="f", world_id="w", name="Home", home_region="Midwest", prestige=60,
                                      momentum=50),
                     GameFederationDB(id="g", world_id="w", name="Rival", home_region="Midwest", prestige=60,
                                      momentum=50),
                     GameFederationDB(id="h", world_id="w", name="Coastal", home_region="Northeast")])
    session.flush()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _show(db, sid, day, region="Midwest", fed="f", show_type="house_show", canceled=False):
    db.add(ShowDB(id=sid, world_id="w", federation_id=fed, name=sid, show_type=show_type, region=region,
                  game_date=f"2026-05-{day:02d}", capacity=5000, is_canceled=canceled))
    db.flush()
    return db.get(ShowDB, sid)


def test_counting_shows_in_the_window(db):
    for i, day in enumerate((3, 6, 9)):
        _show(db, f"mine{i}", day)
    _show(db, "rival", 12, fed="g")                       # other promotions count too
    _show(db, "rival_ppv", 14, region=None, fed="g", show_type="ppv")  # a PPV plays the home region
    _show(db, "elsewhere", 15, region="Northeast")
    _show(db, "cancelled", 16, canceled=True)
    _show(db, "too_old", 1)                               # more than 30 days before June 1
    busy = saturation.crowded(db, "w", "Midwest", "2026-06-01")
    assert busy == {"region": "Midwest", "shows": 5, "free": 4, "fill_change": -0.03}
    assert saturation.crowded(db, "w", "Northeast", "2026-06-01")["fill_change"] == 0


def test_penalty_is_capped(db):
    for day in range(2, 30, 2):
        _show(db, f"s{day}", day)
    assert saturation.crowded(db, "w", "Midwest", "2026-05-31")["fill_change"] == -0.15


def test_it_lowers_attendance_and_shows_on_the_market(db):
    for day in (3, 5, 7, 9, 11, 13, 15):
        _show(db, f"s{day}", day, fed="g")
    show = _show(db, "mine", 31)
    fed = db.get(GameFederationDB, "f")
    crowded_house = vs.attendance_for(db, show, fed, 40.0)[0]
    db.query(ShowDB).filter(ShowDB.federation_id == "g").update({"is_canceled": True})
    db.flush()
    assert vs.attendance_for(db, show, fed, 40.0)[0] > crowded_house
    db.query(ShowDB).filter(ShowDB.federation_id == "g").update({"is_canceled": False})
    db.flush()
    midwest = next(m for m in get_venue_markets(fed, db, "2026-05-31") if m["region"] == "Midwest")
    # Seven rival shows before May 31; the show on May 31 itself isn't before the date.
    assert midwest["saturation"] == {"region": "Midwest", "shows": 7, "free": 4, "fill_change": -0.09}


def test_no_session_or_date_means_no_change(db):
    assert saturation.crowded(None, "w", "Midwest", "2026-05-31") is None
    assert saturation.crowded(db, "w", "Midwest", None) is None
