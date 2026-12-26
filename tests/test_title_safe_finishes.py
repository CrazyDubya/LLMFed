"""A champion beaten by count-out or disqualification keeps the belt."""

import pytest

from core_engine.match_aftermath import process_match_aftermath
from models.game_models import ChampionshipHistoryDB, GameNarrativeLogDB


def _title_match(small, finish, holder="champ"):
    small.fed("home")
    for wid in ("champ", "rival"):
        small.wrestler(wid, fed="home")
    belt = small.title("belt", "home", holder=holder)
    match = small.match("m", ["rival"], ["champ"], finish_type=finish, is_title_match=True, championship_id="belt")
    return belt, match, process_match_aftermath(small.db, match, "2026-03-02")


@pytest.mark.parametrize("finish,how", [("count_out", "count-out"), ("disqualification", "disqualification")])
def test_the_belt_stays_and_the_log_says_why(small, finish, how):
    belt, match, change = _title_match(small, finish)

    assert change is None and belt.current_holder_id == "champ"
    assert small.db.query(ChampionshipHistoryDB).count() == 1
    assert match.notes["title_kept"] == how
    line = small.db.query(GameNarrativeLogDB).filter_by(event_type="title_retained").one().description
    assert line == f"Rival wins by {how}, so Champ keeps the Belt"


def test_a_pin_still_changes_the_title(small):
    belt, _, change = _title_match(small, "pinfall")
    assert change is not None and belt.current_holder_id == "rival"


def test_a_vacant_title_is_not_won_this_way(small):
    belt, _, change = _title_match(small, "count_out", holder=None)
    assert change is None and belt.current_holder_id is None
