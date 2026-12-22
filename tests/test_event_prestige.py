"""Annual event prestige: a returning pay-per-view carries its past editions' reputation into buys."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import event_prestige_service as legacy
from game_service import viewership_service as vs
from models.game_models import Base, GameFederationDB, ShowDB, WorldDB


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(WorldDB(id="w", name="W", current_game_date="2026-08-01"))
    session.add_all([GameFederationDB(id="f", world_id="w", name="Summit", prestige=60, momentum=50),
                     GameFederationDB(id="g", world_id="w", name="Other", prestige=60, momentum=50)])
    session.flush()
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def _show(db, sid, year, rating=None, name="Summer Slamfest", fed="f", show_type="ppv", done=True):
    db.add(ShowDB(id=sid, world_id="w", federation_id=fed, name=name, show_type=show_type,
                  game_date=f"{year}-08-10", is_completed=done, overall_rating=rating))
    db.flush()
    return db.get(ShowDB, sid)


def test_a_first_edition_changes_nothing(db):
    show = _show(db, "now", 2026, done=False)
    assert legacy.prestige(db, show) == {"prestige": 50, "editions": 0, "buys_multiplier": 1.0, "past": []}
    assert legacy.buys_multiplier(db, show) == 1.0


def test_great_past_editions_raise_it_and_poor_ones_lower_it(db):
    _show(db, "y23", 2023, 4.5)                         # +12
    _show(db, "y24", 2024, 4.0)                         # +8
    _show(db, "y25", 2025, 2.5)                         # -4
    _show(db, "other_name", 2025, 5.0, name="Winter War")
    _show(db, "other_fed", 2025, 5.0, fed="g")
    _show(db, "weekly", 2025, 5.0, show_type="weekly")
    show = _show(db, "now", 2026, done=False, name="summer slamfest")
    out = legacy.prestige(db, show)
    assert out["prestige"] == 66 and out["editions"] == 3 and out["buys_multiplier"] == 1.064
    assert [p["date"] for p in out["past"]] == ["2025", "2024", "2023"]


def test_kept_within_bounds_and_only_the_last_five_count(db):
    for year in range(2015, 2026):
        _show(db, f"y{year}", year, 5.0 if year >= 2021 else 1.0)
    show = _show(db, "now", 2026, done=False)
    assert legacy.prestige(db, show)["prestige"] == 100  # five 5-star editions, the older flops ignored
    assert legacy.buys_multiplier(db, show) == 1.2


def test_buys_grow_with_it(db):
    show = _show(db, "now", 2026, done=False)
    fed = db.get(GameFederationDB, "f")
    first = vs.ppv_buys_before_noise(db, show, fed, 50.0)
    _show(db, "y25", 2025, 5.0)
    _show(db, "y24", 2024, 5.0)
    # Two 5-star editions: prestige 82, so 12.8% more buys (within a buy of rounding).
    assert abs(vs.ppv_buys_before_noise(db, show, fed, 50.0) - first * 1.128) <= 1
