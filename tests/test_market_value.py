"""Market value index: popularity, recent stars, age and demand make one 0-100 number."""

import itertools

from game_service import market_value_service as mv
from models.game_models import (
    GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, TalentOfferDB,
)
from tests.test_forecast import _seed
from tests.test_forecast import db  # noqa: F401  (pytest fixture)


def test_index_is_monotonic_in_each_input():
    pops, stars, bids = (10, 40, 70, 100), (1.0, 2.5, 4.0, 5.0), (0, 1, 2, 3, 5)
    for p, s, b in itertools.product(pops, stars, bids):
        here = mv.index(p, s, 28, 28, b)["index"]
        if p < 100:
            assert mv.index(p + 30, s, 28, 28, b)["index"] >= here
        if s < 5.0:
            assert mv.index(p, s + 1.0, 28, 28, b)["index"] >= here
        assert mv.index(p, s, 28, 28, b + 1)["index"] >= here
        for age in range(28, 45):
            assert mv.index(p, s, age + 1, 28, b)["index"] <= mv.index(p, s, age, 28, b)["index"]


def test_age_prime_window():
    assert mv.age_score(24, 28) == mv.age_score(28, 28) == 100
    assert mv.age_score(20, 28) == 100 - 3 * 4
    assert mv.age_score(33, 28) == 100 - 6 * 5
    assert mv.age_score(60, 28) == 0


def test_bounds_and_bands():
    assert mv.index(0, 0.0, 70, 28, 0) == {"index": 0, "band": "Bargain bin",
                                          "parts": {"popularity": 0.0, "stars": 0.0, "age": 0.0, "demand": 0.0}}
    top = mv.index(100, 5.0, 28, 28, 9)
    assert top["index"] == 100 and top["band"] == "Top draw" and top["parts"]["demand"] == 100.0
    assert mv.index(60, None, 28, 28, 0)["parts"]["stars"] == 50.0


def _rated(db, mid, show_id, date, wid, rating):  # noqa: F811
    if db.get(ShowDB, show_id) is None:
        db.add(ShowDB(id=show_id, world_id="w", federation_id="f", name=show_id, show_type="weekly",
                      game_date=date, capacity=1000, is_completed=True))
    db.add(MatchDB(id=mid, world_id="w", is_completed=True, match_rating=rating))
    db.flush()
    db.add(ShowSegmentDB(show_id=show_id, position=1, segment_type="match", match_id=mid))
    db.add(MatchParticipantDB(match_id=mid, wrestler_id=wid, role="competitor", team=0))
    db.flush()


def test_recent_stars_reads_the_last_ten(db):  # noqa: F811
    _seed(db)
    for i in range(12):
        _rated(db, f"old{i}", f"s{i:02d}", f"2026-01-{i + 1:02d}", "cole", 1.0 if i < 2 else 4.0)
    assert mv.recent_stars(db, "cole") == 4.0


def test_demand_counts_rival_promotions_once(db):  # noqa: F811
    _seed(db)
    db.add(GameFederationDB(id="r", world_id="w", name="Rival"))
    db.flush()
    for oid, fed, status in (("o1", "r", "pending"), ("o2", "r", "pending"), ("o3", "f", "pending"),
                             ("o4", "r", "rejected")):
        db.add(TalentOfferDB(id=oid, world_id="w", federation_id=fed, wrestler_id="ace", status=status,
                             offered_date="2026-06-01"))
    db.flush()
    assert mv.bidders(db, "ace") == 2
    value = mv.for_wrestler(db, db.get(GameWrestlerDB, "ace"))
    assert value["parts"]["demand"] == round(2 / 3 * 100, 1)
