"""Promo craft: promos and promo battles slowly raise charisma, with diminishing returns and a cap."""

from game_service import promo_battle_service as battles
from game_service import promo_craft_service as craft
from game_service.show_simulation_service import _complete_promo
from models.game_models import (
    GameWrestlerDB, PromoDB, ShowDB, ShowSegmentDB, WrestlerStatsDB,
)
from tests.test_promo_battles import GOOD, _world
from tests.test_promo_battles import db  # noqa: F401  (pytest fixture)


def _stats(charisma, xp=0):
    return WrestlerStatsDB(wrestler_id="x", charisma=charisma, promo_xp=xp)


def _promos_to_next_point(charisma, rating=4.0):
    stats, count = _stats(charisma), 0
    while stats.charisma == charisma:
        craft.add_points(stats, craft.points_for_rating(rating))
        count += 1
    return count


def test_points_follow_the_promo_rating():
    assert craft.points_for_rating(None) == 0
    assert craft.points_for_rating(2.4) == 0
    assert craft.points_for_rating(2.5) == 2
    assert craft.points_for_rating(4.0) == 8
    assert craft.points_for_rating(5.0) == 12


def test_curve_has_diminishing_returns():
    assert craft.points_needed(30) == craft.points_needed(50) == 20
    assert craft.points_needed(70) == 40
    green, seasoned, veteran = (_promos_to_next_point(c) for c in (40, 70, 85))
    assert green < seasoned < veteran
    assert (green, seasoned, veteran) == (3, 5, 7)


def test_points_carry_over_and_can_raise_more_than_one_point():
    stats = _stats(50, xp=15)
    result = craft.add_points(stats, 30)
    assert result == {"points": 30, "charisma": 52, "raised": 2, "capped": False}
    assert stats.promo_xp == 45 - 20 - 21


def test_cap_stops_growth():
    stats = _stats(89, xp=50)
    result = craft.add_points(stats, 12)
    assert stats.charisma == craft.CHARISMA_CAP and stats.promo_xp == 0 and result["capped"]
    assert craft.add_points(stats, 12)["raised"] == 0 and stats.charisma == craft.CHARISMA_CAP
    above = _stats(95)
    craft.add_points(above, 12)
    assert above.charisma == 95 and above.promo_xp == 0
    assert craft.progress(above)["needed"] is None


def test_bad_promo_teaches_nothing():
    stats = _stats(60, xp=5)
    assert craft.add_points(stats, craft.points_for_rating(1.5)) is None
    assert (stats.charisma, stats.promo_xp) == (60, 5)


def test_show_promo_banks_craft(db):  # noqa: F811
    db.add(ShowDB(id="s", world_id="w", federation_id="home", name="Weekly", game_date="2026-04-01",
                  show_type="weekly"))
    db.add(PromoDB(id="p", world_id="w", wrestler_id="kid", content=GOOD))
    db.flush()
    seg = ShowSegmentDB(id="seg", show_id="s", position=1, segment_type="promo", promo_id="p")
    db.add(seg)
    db.flush()
    _complete_promo(db, seg, db.get(ShowDB, "s"), 4.5, [])
    stats = db.query(WrestlerStatsDB).filter_by(wrestler_id="kid").one()
    assert seg.is_completed and stats.promo_xp == 10 and stats.charisma == 60


def test_battle_teaches_both_speakers(db):  # noqa: F811
    b = battles.start_battle(db, _world(db), "u-p", "kid", "ai", GOOD)
    assert b.status == "judged"
    learned = b.effects["promo_craft"]
    assert set(learned) == {"kid", "ai"}
    if b.winner_wrestler_id:
        loser = "ai" if b.winner_wrestler_id == "kid" else "kid"
        assert learned[b.winner_wrestler_id]["points"] == craft.BATTLE_WIN_POINTS
        assert learned[loser]["points"] == craft.BATTLE_LOSS_POINTS
    else:
        assert all(v["points"] == craft.BATTLE_DRAW_POINTS for v in learned.values())
    assert db.get(GameWrestlerDB, "kid").stats.promo_xp > 0
