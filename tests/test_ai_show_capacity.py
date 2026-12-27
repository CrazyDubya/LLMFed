"""AI promotions book buildings they can fill."""

import pytest

from game_service.world_ticker import WorldTicker, weekly_capacity
from models.game_models import ShowDB


@pytest.mark.parametrize("recent,prestige,expected", [
    ([], 50, 4_000),                                  # a new promotion goes by its name
    ([(1_700, 5_000), (1_700, 5_000)], 50, 2_000),    # empty seats: smaller next time
    ([(4_000, 4_000)] * 4, 50, 4_700),                # sold out: one size up
    ([(9_000, 9_000)] * 4, 50, 9_800),                # as big as its name allows
    ([(18_000, 18_000)] * 4, 100, 18_000),
    ([(20, 500)], 5, 500),
])
def test_the_building_follows_the_crowd(recent, prestige, expected):
    assert weekly_capacity(recent, prestige) == expected


def test_a_small_promotion_stops_booking_arenas(small):
    fed = small.fed("tiny", prestige=10)
    for i in range(6):
        small.wrestler(f"w{i}", fed="tiny")
    for i in range(4):
        small.show(f"old{i}", "tiny", day=f"2026-02-0{i + 1}", show_type="weekly", is_completed=True, attendance=800,
                   capacity=8_000)
    WorldTicker(small.db, "w")._npc_book_weekly_show(fed)
    booked = small.db.query(ShowDB).filter(ShowDB.is_completed.is_(False)).one()
    assert 800 <= booked.capacity <= 1_100
