"""Moment cards: what a finished show leaves worth keeping."""

from game_service.show_page_service import show_page
from models.game_models import ShowDB


def _night(small):
    small.fed("apex")
    for w in ("ana", "bo", "cy", "new"):
        small.wrestler(w, "apex", popularity=70 if w == "new" else 50, hometown="Reno" if w == "new" else None)
    small.show("first", "apex", "2026-02-20", is_completed=True)
    small.match("old", ["ana"], ["bo"], show="first")
    small.match("old2", ["cy"], ["bo"], show="first", position=2)
    small.show("big", "apex", "2026-03-01", is_completed=True)
    small.title("belt", "apex", holder="ana", since="2026-03-01")
    small.match("classic", ["ana"], ["bo"], show="big", match_rating=5.0, championship_id="belt", is_title_match=True)
    small.match("fine", ["new"], ["cy"], show="big", position=2, match_rating=3.0)


def test_a_title_change_a_classic_and_a_debut_each_get_a_card(small):
    _night(small)
    cards = show_page(small.db, small.db.get(ShowDB, "big"))["moments"]
    assert [(c["kind"], c["headline"], c["line"]) for c in cards] == [
        ("title", "Ana", "Belt"), ("classic", "Ana vs Bo", "Ana won"), ("debut", "New", "From Reno")]
    assert cards[1]["badge"] == "Five-star match" and cards[1]["stars"] == 5.0


def test_a_first_night_is_not_a_wall_of_debuts_and_an_upcoming_show_has_none(small):
    _night(small)
    assert show_page(small.db, small.db.get(ShowDB, "first"))["moments"] == []
    small.show("next", "apex", "2026-03-09")
    assert show_page(small.db, small.db.get(ShowDB, "next"))["moments"] == []
