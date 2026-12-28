"""Fantasy teams: five wrestlers under a cap, scored from what happens to them after they're picked."""

import pytest

from game_service import fantasy_service as fantasy
from game_service import world_notes
from models.game_models import ContractDB, UserDB


@pytest.fixture
def league(small):
    small.fed("war", is_npc=False)
    small.fed("rival")
    for n in range(8):
        small.wrestler(f"w{n}", fed="rival", popularity=40 + 5 * n)  # 40 to 75
    small.wrestler("mine", fed="war", popularity=10)
    small.add(UserDB(id="ana", username="ana", email="ana@example.test", password_hash="x"))
    return small


FIVE = ["w0", "w1", "w2", "w3", "w4"]


def _draft(small, five=FIVE, user="ana", name=None):
    fantasy.draft(small.db, small.world, user, five, name)


def _mine(small):
    return next(r for r in fantasy.view(small.db, small.world, "ana")["board"] if r["you"])


def _night(small, day, winner, loser, rating=3.0):
    show = small.show(f"s-{day}", "rival", day=day, is_completed=True)
    small.match(f"m-{day}", [winner], [loser], show=show.id, match_rating=rating)


def test_the_cap_and_the_five(league):
    with pytest.raises(ValueError, match="popularity. The cap is 275"):
        _draft(league, ["w3", "w4", "w5", "w6", "w7"])
    with pytest.raises(ValueError, match="5 different"):
        _draft(league, ["w0"] * 5)
    with pytest.raises(ValueError, match="under contract"):
        _draft(league, FIVE[:4] + ["nobody"])
    _draft(league)
    with pytest.raises(ValueError, match="have a team"):
        _draft(league)


def test_points_start_the_day_after_the_draft(league):
    _night(league, "2026-03-02", "w0", "w1")
    _draft(league, name="  Dark   Horses ")
    _night(league, "2026-03-03", "w0", "w7")          # a win: 3
    _night(league, "2026-03-04", "w7", "w1", 4.5)     # a loss in a classic: 1 + 2
    league.title("belt", "rival", holder="w2", since="2026-03-05")  # 10
    league.world.current_game_date = "2026-03-06"
    row = _mine(league)
    assert row["name"] == "Dark Horses" and row["points"] == 16
    assert {p["name"]: p["points"] for p in row["picks"]} == {"W0": 3, "W1": 3, "W2": 10, "W3": 0, "W4": 0}


def test_a_swap_keeps_what_was_earned_and_waits_four_weeks(league):
    _draft(league)
    _night(league, "2026-03-03", "w0", "w7")
    league.world.current_game_date = "2026-03-04"
    fantasy.swap(league.db, league.world, "ana", "w0", "w5")
    _night(league, "2026-03-05", "w5", "w0")
    league.world.current_game_date = "2026-03-06"
    assert _mine(league)["points"] == 6  # w0's win before, w5's win after, and not w0's loss
    with pytest.raises(ValueError, match="again from 2026-04-01"):
        fantasy.swap(league.db, league.world, "ana", "w5", "w0")
    assert not fantasy.view(league.db, league.world, "ana")["can_pick"]
    league.world.current_game_date = "2026-04-01"
    with pytest.raises(ValueError, match="cap"):
        league.db.get(fantasy.GameWrestlerDB, "w7").popularity = 100
        fantasy.swap(league.db, league.world, "ana", "w1", "w7")
    fantasy.swap(league.db, league.world, "ana", "w1", "w0")


def test_pundits_join_with_teams_of_their_own(league):
    _draft(league)
    board = fantasy.view(league.db, league.world, "ana")["board"]
    assert {r["name"] for r in board if r["pundit"]} == set(fantasy.PUNDITS.values())
    for r in board:
        assert len(r["picks"]) == fantasy.SIZE and sum(p["price"] for p in r["picks"]) <= fantasy.CAP
    assert board[0]["name"] == "ana's five"  # level on points, a person goes first


def test_the_year_ends_and_starts_again(league):
    _draft(league)
    _night(league, "2026-06-01", "w0", "w1")
    assert fantasy.new_year(league.db, league.world, "2026-12-31", league.log) == []
    league.world.current_game_date = "2027-01-01"
    said = fantasy.new_year(league.db, league.world, "2027-01-01", league.log)
    assert "2026 fantasy league" in said[0]
    seen = fantasy.view(league.db, league.world, "ana")
    assert seen["year"] == "2027" and seen["board"] == [] and seen["champions"][0]["year"] == "2026" and not seen["drafted"]
    assert fantasy.new_year(league.db, league.world, "2027-01-01", league.log) == []
    league.world.current_game_date = "2027-12-02"
    with pytest.raises(ValueError, match="too late"):
        _draft(league)


def test_nobody_picks_results_they_decide(small_api):
    small = small_api.small
    small.fed("war", is_npc=False)
    small.fed("rival")
    for n in range(6):
        small.wrestler(f"w{n}", fed="rival", popularity=40)
    small.wrestler("mine", fed="war", popularity=10)
    small_api.player("boss", fed="war")
    small_api.player("star", wrestler="w0")
    small.db.commit()
    small_api.as_user("boss")
    assert "mine" not in {c["id"] for c in small_api.get("/worlds/w/fantasy")["choices"]}
    small_api.put("/worlds/w/fantasy", {"wrestler_ids": ["mine", "w1", "w2", "w3", "w4"]}, status=409)
    assert small_api.put("/worlds/w/fantasy", {"wrestler_ids": ["w0", "w1", "w2", "w3", "w4"]})["drafted"]
    small_api.as_user("star")
    small_api.put("/worlds/w/fantasy", {"wrestler_ids": ["w0", "w1", "w2", "w3", "w4"]}, status=409)
    small_api.put("/worlds/w/fantasy", {"wrestler_ids": ["w5", "w1", "w2", "w3", "w4"]})
    assert len(small_api.get("/worlds/w/fantasy")["board"]) == 5
    small_api.post("/worlds/w/fantasy/swap", {"out": "w1", "into": "w2"}, status=409)
    small_api.as_user("stranger")
    small_api.get("/worlds/w/fantasy", status=404)
    assert world_notes.load(small.db, "w", fantasy.KEY)["teams"].keys() >= {"boss", "star"}
    assert small.db.query(ContractDB).count() == 7
