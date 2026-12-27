"""Crowd memory per city: a market remembers the promotion's last show there, and forgets with time."""

from game_service import crowd_memory_service as memory, viewership_service as vs
from game_service.world_service import get_venue_markets
from models.game_models import GameFederationDB, ShowDB
from tests.test_forecast import _seed
from tests.test_forecast import db  # noqa: F401  (pytest fixture)


def _past(db, sid, date, rating, region="Midwest", show_type="weekly", canceled=False):  # noqa: F811
    db.add(ShowDB(id=sid, world_id="w", federation_id="f", name=sid.title(), show_type=show_type,
                  region=region, game_date=date, is_completed=True, overall_rating=rating,
                  is_canceled=canceled, capacity=5000))
    db.flush()


def _setup(db):  # noqa: F811
    show = _seed(db)
    show.region = "Midwest"
    fed = db.get(GameFederationDB, "f")
    fed.home_region = "Northeast"
    db.flush()
    return show, fed


def test_no_past_show_means_no_memory(db):  # noqa: F811
    show, fed = _setup(db)
    assert memory.fill_change(db, show, fed) == 0.0


def test_a_great_night_warms_and_a_dud_cools(db):  # noqa: F811
    show, fed = _setup(db)
    _past(db, "great", "2026-06-01", 5.0)
    assert memory.fill_change(db, show, fed) == round(0.08 * (1 - 1 / 90), 4)
    _past(db, "dud", "2026-06-01", 1.0, region="Midwest")
    db.get(ShowDB, "great").game_date = "2026-05-31"
    db.flush()
    assert memory.fill_change(db, show, fed) < 0


def test_only_the_last_show_in_that_market_counts(db):  # noqa: F811
    show, fed = _setup(db)
    _past(db, "older", "2026-05-01", 5.0)
    _past(db, "elsewhere", "2026-05-30", 1.0, region="Southwest")
    _past(db, "canceled", "2026-05-31", 1.0, canceled=True)
    mem = memory.memory(db, fed, "Midwest", show.game_date)
    assert mem["show"] == "Older" and mem["days_ago"] == 32 and mem["fill_change"] > 0


def test_memory_fades_to_nothing(db):  # noqa: F811
    show, fed = _setup(db)
    _past(db, "great", "2026-05-02", 4.0)
    near = memory.fill_change(db, show, fed)
    db.get(ShowDB, "great").game_date = "2026-02-01"
    db.flush()
    assert 0 < near and memory.fill_change(db, show, fed) == 0.0


def test_ppvs_play_the_home_market(db):  # noqa: F811
    show, fed = _setup(db)
    _past(db, "ppv", "2026-06-01", 5.0, region="Midwest", show_type="ppv")
    assert memory.fill_change(db, show, fed) == 0.0
    assert memory.memory(db, fed, "Northeast", show.game_date)["show"] == "Ppv"


def test_memory_moves_attendance(db):  # noqa: F811
    show, fed = _setup(db)
    fed.prestige = 30
    db.flush()
    plain = vs.attendance_for(db, show, fed, 20.0)[0]
    _past(db, "great", "2026-06-01", 5.0)
    assert vs.attendance_for(db, show, fed, 20.0)[0] > plain


def test_venue_markets_carry_the_memory(db):  # noqa: F811
    show, fed = _setup(db)
    _past(db, "great", "2026-06-01", 4.5)
    markets = {m["region"]: m for m in get_venue_markets(fed, db, "2026-06-02")}
    assert markets["Midwest"]["crowd_memory"]["show"] == "Great"
    assert markets["Southwest"]["crowd_memory"] is None
    assert get_venue_markets(fed)[0]["crowd_memory"] is None
