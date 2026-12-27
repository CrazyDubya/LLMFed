"""Orders for Draft my card: the drafted card changes as little as it takes to follow them."""

from types import SimpleNamespace

import pytest

from game_service import draft_orders
from game_service.draft_orders import Orders


def _roster(*names, women=()):
    return [SimpleNamespace(id=n, name=n.title(), popularity=90 - 5 * i, gender="f" if n in women else "m")
            for i, n in enumerate(names)]


def _match(*ids, winner=None, **kw):
    return {"kind": "match", "participants": [{"id": i, "name": i.title()} for i in ids], "match_type": "singles",
            "stipulation": None, "is_title_match": False, "championship_id": None, "championship_name": None,
            "planned_winner_id": winner or ids[0], "planned_winner_name": (winner or ids[0]).title(),
            "planned_finish": "pinfall", "request_id": None, "reason": "", **kw}


def _promo(who):
    return {"kind": "promo", "wrestler_id": who, "wrestler_name": who.title(), "reason": ""}


def _same(people):
    return len({p.gender for p in people}) == 1


def _apply(card, orders, roster, holders=None):
    return draft_orders.apply(card, orders, roster, _same, holders)


def _pairs(card):
    return [tuple(p["id"] for p in s["participants"]) for s in card if s["kind"] == "match"]


PEOPLE = _roster("ace", "bo", "cy", "dee", "eli", "flo")


def test_no_orders_change_nothing():
    assert not Orders()
    card = [_match("ace", "bo")]
    assert _apply(card, Orders(), PEOPLE) == [] and _pairs(card) == [("ace", "bo")]


def test_someone_who_must_be_on_gets_a_match_of_their_own_when_theres_room():
    card = [_match("ace", "bo"), _match("cy", "dee")]
    assert _apply(card, Orders(must_use=["flo"]), PEOPLE) == []
    assert _pairs(card) == [("flo", "eli"), ("ace", "bo"), ("cy", "dee")]


def test_with_a_fixed_length_they_take_the_lesser_name_s_place():
    card = [_match("ace", "bo"), _match("cy", "dee")]
    assert _apply(card, Orders(must_use=["flo"], matches=2), PEOPLE) == []
    assert _pairs(card) == [("ace", "flo"), ("cy", "dee")]


def test_kept_apart_people_trade_places_when_nobody_is_spare():
    card = [_match("ace", "bo"), _match("cy", "dee")]
    assert _apply(card, Orders(keep_apart=[("ace", "bo")]), PEOPLE[:4]) == []
    assert all(set(p) != {"ace", "bo"} for p in _pairs(card))
    assert sorted(i for p in _pairs(card) for i in p) == ["ace", "bo", "cy", "dee"]


def test_winners_win_and_never_meet():
    card = [_match("ace", "bo", planned_finish="disqualification"), _match("cy", "dee")]
    assert _apply(card, Orders(winners=["bo", "ace"]), PEOPLE[:4]) == []
    won = {s["planned_winner_id"] for s in card}
    assert won == {"ace", "bo"} and all(s["planned_finish"] == "pinfall" for s in card)


def test_keeping_the_champion_off_takes_the_title_off_too():
    card = [_match("ace", "bo", is_title_match=True, championship_id="belt", championship_name="Belt"), _promo("ace")]
    assert _apply(card, Orders(keep_off=["ace"]), PEOPLE, {"belt": "ace"}) == []
    assert _pairs(card) == [("cy", "bo")] and not card[0]["is_title_match"]
    assert len(card) == 1


def test_a_champion_and_a_granted_request_stay_put():
    card = [_match("ace", "bo", is_title_match=True, championship_id="belt"), _match("cy", "dee", request_id="r")]
    missed = _apply(card, Orders(must_use=["eli"], matches=2), PEOPLE[:5], {"belt": "ace"})
    assert missed == [] and _pairs(card) == [("ace", "eli"), ("cy", "dee")]


def test_what_cant_be_done_is_said_plainly():
    roster = _roster("ace", "bo", "zoe", women=("zoe",))
    card = [_match("ace", "bo")]
    missed = _apply(card, Orders(must_use=["zoe", "ghost"], matches=4), roster)
    assert missed == ["There was no match to put Zoe in.", "Someone you named can't wrestle on this show.",
                      "You asked for 4 matches; this card has 1."]


@pytest.mark.parametrize("want", [1, 2, 3])
def test_the_card_is_the_length_you_asked_for(want):
    card = [_match("ace", "bo", is_title_match=True, championship_id="belt"), _match("cy", "dee")]
    assert _apply(card, Orders(matches=want), PEOPLE) == []
    assert len(_pairs(card)) == want and ("ace", "bo") in _pairs(card)
