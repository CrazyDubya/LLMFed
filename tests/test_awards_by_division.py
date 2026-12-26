"""Wrestler of the Year and Rising Star, for the men and for the women."""

import pytest

from game_service import season_service as season
from models.game_models import SeasonAwardDB
from tests.small_world import TODAY


@pytest.fixture
def year(small):
    small.fed("mine")
    small.show("raw", "mine", day="2026-02-01", is_completed=True)
    for wid, gender, age, popularity in (("ace", "male", 35, 95), ("bo", "male", 24, 80), ("cy", "male", 23, 60),
                                         ("di", "female", 33, 70), ("ev", "female", 22, 40),
                                         ("jo", "non_binary", 25, 90)):
        small.wrestler(wid, "mine", gender=gender, age=age, popularity=popularity)
    small.match("m1", ["ace"], ["bo"], show="raw", match_rating=4.0)
    small.match("m2", ["cy"], ["jo"], show="raw", position=2, match_rating=3.0)
    small.match("m3", ["di"], ["ev"], show="raw", position=3, match_rating=3.5)
    return small


def _names(awards):
    return {a.category: [n["id"] for n in a.nominees] for a in awards if a.category in season.SPLIT_FROM}


def test_each_division_has_its_own_lists(year):
    made = _names(season.nominate(year.db, year.world, TODAY))
    # Jo can be on either list, and is on one of them
    assert made == {"wrestler_men": ["ace", "bo", "jo", "cy"], "wrestler_women": ["di", "ev"],
                    "rising_men": ["bo", "jo", "cy"], "rising_women": ["ev"]}
    done = {a.category: a.winner_id for a in season.announce(year.db, year.world, "2026-12-31")}
    assert done["wrestler_men"] == "ace" and done["wrestler_women"] == "di"
    lines = season.award_lines(year.db.query(SeasonAwardDB).all())
    assert [line.split(":")[0] for line in lines[:2]] == ["Men's Wrestler of the Year", "Women's Wrestler of the Year"]


def test_a_year_that_already_has_the_shared_award_keeps_it(year):
    year.add(SeasonAwardDB(world_id="w", year=2026, category="wrestler", status="nominated",
                           nominees=[{"id": "ace", "label": "Ace", "writers": 1, "fans": 1}]))
    assert set(_names(season.nominate(year.db, year.world, TODAY))) == {"rising_men", "rising_women"}
    season.announce(year.db, year.world, "2026-12-31")
    view = season.view(year.db, year.world, None, None)
    assert view["awards"][0]["name"] == "Wrestler of the Year" and view["awards"][0]["winner_id"] == "ace"
