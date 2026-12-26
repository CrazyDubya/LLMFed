"""Draws leave a mark, and every side-against-side match counts for a tag team."""

import pytest

from core_engine.match_aftermath import process_match_aftermath
from models.game_models import GameWrestlerDB, TagTeamDB, WrestlerHistoryDB, WrestlerRelationshipDB

DAY = "2026-03-02"


def test_a_draw_counts_as_a_match_wrestled(small):
    small.fed("home")
    small.wrestler("a", fed="home", win_streak=4, last_booked_date="2026-01-01")
    small.wrestler("b", fed="home", win_streak=-3)
    belt = small.title("belt", "home", holder="a")
    match = small.match("m", [], ["a", "b"], finish_type="time_limit_draw", match_rating=4.0, is_title_match=True,
                        championship_id="belt")

    assert process_match_aftermath(small.db, match, DAY) is None

    a, b = small.db.get(GameWrestlerDB, "a"), small.db.get(GameWrestlerDB, "b")
    assert (a.win_streak, b.win_streak) == (0, 0)
    assert a.last_booked_date == b.last_booked_date == DAY
    assert (a.popularity, a.morale) == (50, 60)
    assert belt.current_holder_id == "a"
    assert {(h.wrestler_id, h.event_type) for h in small.db.query(WrestlerHistoryDB)
            if h.event_type.startswith("match_")} == {("a", "match_draw"), ("b", "match_draw")}
    assert small.db.query(WrestlerRelationshipDB).one().matches_together == 1


@pytest.mark.parametrize("kind,winners,losers", [
    ("tag_team", ["a", "b"], ["c", "d"]),
    ("mixed_tag", ["a", "b"], ["c", "d"]),
    ("war_games", ["a", "b", "e"], ["c", "d", "f"]),
    ("handicap", ["a", "b"], ["c"]),
])
def test_every_team_format_moves_the_teams_record(small, kind, winners, losers):
    small.fed("home")
    for wid in [*winners, *losers]:
        small.wrestler(wid, fed="home")
    good = small.add(TagTeamDB(world_id="w", name="Good", wrestler1_id="a", wrestler2_id="b", team_chemistry=50))
    match = small.match("m", winners, losers, match_type=kind)
    process_match_aftermath(small.db, match, DAY)
    assert (good.wins, good.losses, good.team_chemistry) == (1, 0, 55)


def test_partners_in_a_free_for_all_are_not_a_team(small):
    small.fed("home")
    for wid in "abc":
        small.wrestler(wid, fed="home")
    team = small.add(TagTeamDB(world_id="w", name="T", wrestler1_id="a", wrestler2_id="b", team_chemistry=50))
    process_match_aftermath(small.db, small.match("m", ["c"], ["a", "b"], match_type="triple_threat"), DAY)
    assert (team.wins, team.losses) == (0, 0)
