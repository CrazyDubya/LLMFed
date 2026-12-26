"""Arguing with the board: a harder target for more money, or one traded away."""

import pytest

from game_service import owner_target_service as ots

APRIL = "2026-04-05"


@pytest.fixture
def fed(small):
    small.world.current_game_date = APRIL
    row = small.fed("mine", is_npc=False, budget=100_000.0)
    ots.current(small.db, row, APRIL)
    return row


def _night(small, rating=3.5, attendance=900):
    small.show("s", "mine", day="2026-05-01", is_completed=True, overall_rating=rating, attendance=attendance,
               capacity=1000)


def test_a_harder_target_pays_double(small, fed):
    row = ots.argue(small.db, fed, APRIL, "rating")
    assert row.targets["rating"]["goal"] == 3.1 and row.targets["rating"]["pays"] == 2
    with pytest.raises(ots.OwnerTargetError, match="as hard as"):
        ots.argue(small.db, fed, APRIL, "rating")
    _night(small)
    ots.tick(small.db, small.world, "2026-07-01")
    assert row.reward == 40_000.0 and fed.prestige == 51


def test_a_harder_target_missed_pays_nothing(small, fed):
    row = ots.argue(small.db, fed, APRIL, "rating")
    _night(small, rating=3.0)
    ots.tick(small.db, small.world, "2026-07-01")
    assert row.reward == 20_000.0 and "2 of 3" in row.verdict


def test_trading_one_away_leaves_two_to_meet(small, fed):
    row = ots.argue(small.db, fed, APRIL, "fill", trade_away="money")
    assert row.targets["fill"]["goal"] == 0.7 and row.targets["fill"]["pays"] == 1
    view = ots.view(small.db, fed, APRIL)["current"]
    assert [t["key"] for t in view["targets"]] == ["rating", "fill"] and view["dropped"] == "In the black"
    with pytest.raises(ots.OwnerTargetError, match="already dropped"):
        ots.argue(small.db, fed, APRIL, "rating", trade_away="fill")
    with pytest.raises(ots.OwnerTargetError, match="isn't one of"):
        ots.argue(small.db, fed, APRIL, "money")
    _night(small)
    fed.budget = 1_000.0
    ots.tick(small.db, small.world, "2026-07-01")
    assert row.reward == 20_000.0 and "every target met" in row.verdict


def test_what_the_board_wont_hear(small, fed):
    with pytest.raises(ots.OwnerTargetError, match="a different one"):
        ots.argue(small.db, fed, APRIL, "fill", trade_away="fill")
    fed.budget = -5.0
    with pytest.raises(ots.OwnerTargetError, match="in debt"):
        ots.argue(small.db, fed, APRIL, "fill", trade_away="money")
    fed.budget = 100_000.0
    ots.argue(small.db, fed, APRIL, "fill")
    with pytest.raises(ots.OwnerTargetError, match="already agreed"):
        ots.argue(small.db, fed, APRIL, "rating", trade_away="fill")
    # Late in the quarter is fine only while no show has run
    assert ots.view(small.db, fed, "2026-05-20")["current"]["can_argue"]
    _night(small)
    with pytest.raises(ots.OwnerTargetError, match="first 14 days"):
        ots.argue(small.db, fed, "2026-05-20", "rating")


def test_the_money_target_asks_for_real_growth(small, fed):
    assert ots.argue(small.db, fed, APRIL, "money").targets["money"]["goal"] == 25_000
    rich = small.fed("rich", is_npc=False, budget=2_000_000.0)
    assert ots.argue(small.db, rich, APRIL, "money").targets["money"]["goal"] == 100_000


def test_only_the_promoter_argues(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False)
    small.fed("other", is_npc=False)
    small_api.player("owner", fed="mine")
    small_api.player("rival", fed="other")
    small.db.commit()
    url = "/federations/mine/owner-targets/argue"
    small_api.as_user("rival").post(url, {"harder": "rating"}, 403)
    view = small_api.as_user("owner").post(url, {"harder": "rating", "trade_away": "money"})
    assert view["current"]["targets"][0]["harder"] and view["current"]["dropped"] == "In the black"
    small_api.post(url, {"harder": "money"}, 409)
