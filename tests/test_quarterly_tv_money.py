"""TV money moves on the first Sunday of every quarter, whatever day a world began."""

from datetime import date, timedelta

import pytest

from game_service import inter_federation_service as tv
from models.game_models import FederationBusinessDB

SUNDAY = "2026-04-05"


def _run(small, day=SUNDAY):
    small.world.current_game_date = day
    small.lines.clear()
    tv.adjust_tv_deals(small.db, small.world, small.lines, small.log)
    return list(small.lines)


@pytest.mark.parametrize("year", [2026, 2027, 2028])
def test_four_times_a_year(year):
    days = [date(year, 1, 1) + timedelta(days=i) for i in range(365)]
    hits = [d.isoformat() for d in days if tv.is_quarter_sunday(d.isoformat())]
    assert len(hits) == 4 and {h[5:7] for h in hits} == {"01", "04", "07", "10"}


def test_an_ai_promotion_gets_a_slot_and_a_player_has_to_sign_one(small):
    ai, mine = small.fed("ai"), small.fed("mine", is_npc=False)
    assert _run(small, "2026-04-12") == []

    lines = _run(small)
    assert ai.tv_deal_value > 5000 and not mine.tv_deal_value
    assert lines == [f"AI lands a weekly TV slot worth ${ai.tv_deal_value:,.0f}"]


def test_hot_goes_up_cold_goes_down_and_a_signed_deal_holds(small):
    hot = small.fed("hot", momentum=80, tv_deal_value=10_000)
    cold = small.fed("cold", momentum=0, tv_deal_value=10_000)
    even = small.fed("even", momentum=50, tv_deal_value=10_000)
    signed = small.fed("signed", momentum=90, tv_deal_value=10_000)
    small.add(FederationBusinessDB(federation_id="signed", world_id="w", tv_contract={"weekly_fee": 10_000}))

    lines = _run(small)
    assert 11_000 <= hot.tv_deal_value <= 12_000 and 8_500 <= cold.tv_deal_value <= 9_500
    assert even.tv_deal_value == signed.tv_deal_value == 10_000
    assert len(lines) == 2
