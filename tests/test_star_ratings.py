"""Your own star ratings: yours alone, next to the game's."""

import pytest

from game_service import star_rating_service as stars
from models.game_models import MatchDB


@pytest.fixture
def seen(small_api):
    s = small_api.small
    s.fed("red", is_npc=False)
    for wid in ("ana", "bo"):
        s.wrestler(wid, "red")
    s.show("big", "red", "2026-02-14", is_completed=True)
    for mid, rating in (("m", 3.25), ("n", 4.5), ("late", None)):
        s.match(mid, ["ana"], ["bo"], show="big", match_rating=rating, is_completed=mid != "late")
    small_api.player("r", fed="red")
    s.fed("blue", is_npc=False)
    small_api.player("b", fed="blue")
    s.db.commit()
    return small_api.as_user("r")


def give(api, mid, value, status=200):
    return api.put(f"/matches/{mid}/my-stars", {"stars": value}, status)


def test_a_rating_is_yours_and_can_be_changed_or_taken_back(seen):
    assert seen.get("/matches/m/my-stars") == {"match_id": "m", "yours": None, "game": 3.25, "average": None, "raters": 0}
    assert give(seen, "m", 5)["yours"] == 5
    assert give(seen, "m", 0)["yours"] == 0  # no stars is a rating
    assert give(seen, "m", None)["raters"] == 0


def test_others_see_an_average_once_there_are_two(seen):
    give(seen, "m", 5)
    assert seen.as_user("b").get("/matches/m/my-stars")["average"] is None
    assert give(seen, "m", 4)["average"] == 4.5
    seen.as_user("stranger").get("/matches/m/my-stars", 404)


def test_halves_from_nothing_to_five_and_only_what_happened(seen):
    give(seen, "m", 5.5, 422)
    assert "halves" in give(seen, "m", 3.3, 409)["message"]
    assert "hasn't happened" in give(seen, "late", 3, 409)["message"]


def test_the_list_says_where_you_disagree(seen, monkeypatch):
    give(seen, "m", 5)
    give(seen, "n", 4.5)
    page = seen.get("/worlds/w/my-stars")
    assert (page["count"], page["lean"]) == (2, 0.88)
    assert [r["match_id"] for r in page["favorites"]] == ["m", "n"]
    assert [(r["match_id"], r["apart"], r["names"], r["show"]) for r in page["arguments"]] == [("m", 1.75, ["Ana", "Bo"], "Big")]
    assert seen.as_user("b").get("/worlds/w/my-stars")["count"] == 0
    monkeypatch.setattr(stars, "KEPT", 1)
    give(seen.as_user("r"), "m", 5)
    assert [r["match_id"] for r in seen.get("/worlds/w/my-stars")["favorites"]] == ["m"]


def test_a_shows_results_are_its_matches_with_your_stars(seen):
    give(seen, "m", 5)
    rows = seen.get("/shows/big/results")
    assert [r["id"] for r in rows] == ["m", "n", "late"]
    for row in rows:
        assert row.pop("my_stars") == seen.get(f"/matches/{row['id']}/my-stars")
        assert row == seen.get(f"/matches/{row['id']}")
    outside = seen.as_user("stranger").get("/shows/big/results")
    assert [r["my_stars"] for r in outside] == [None] * 3
    seen.get("/shows/nope/results", 404)


def test_a_shows_results_hide_a_planned_finish_from_everyone_but_the_booker(seen):
    s = seen.small
    s.db.get(MatchDB, "late").winner_id = "ana"
    s.db.commit()
    assert seen.get("/shows/big/results")[2]["winner_id"] == "ana"
    rows = seen.as_user("b").get("/shows/big/results")
    assert rows[2]["winner_id"] is None and rows[2]["id"] == "late"
    assert rows[0]["winner_id"] == seen.get("/matches/m")["winner_id"]
