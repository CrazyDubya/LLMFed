"""A celebrity who trains for weeks and wrestles."""

import random

import pytest

from core_engine.match_engine import MatchSimulator
from game_service import celebrity_service as cs, show_service, show_simulation_service as sim
from models.game_models import CelebrityAppearanceDB, GameNarrativeLogDB
from tests.test_match_engine import _make_participant


@pytest.fixture
def big_night(small):
    small.fed("mine", is_npc=False, weekly_revenue=0.0)
    small.show("big", "mine", "2026-04-01", capacity=10_000)  # 30 days out
    for wid in ("ada", "bea", "cal"):
        small.wrestler(wid, "mine", stats={"psychology": 80, "technical": 80})
    return small


def _show(small, sid="big"):
    from models.game_models import ShowDB
    return small.db.get(ShowDB, sid)


def _book(small, key="viktor_lanz", trainer="cal"):
    return cs.book(small.db, _show(small), key, "wrestles", "ada", trainer)


def test_training_adds_up(big_night):
    row = _book(big_night)
    assert row.fee == 40_000
    assert cs.skill(big_night.db, row, "2026-03-02") == 40 + 12  # an athlete with a good trainer
    assert cs.skill(big_night.db, row, "2026-04-01") == 82
    row.celebrity = "tess_monroe"
    assert cs.skill(big_night.db, row, "2026-04-01") == 57
    assert cs.embarrassment_risk(82, 0.05) < cs.embarrassment_risk(57, 0.15)


def test_what_it_takes_to_book_one(big_night):
    big_night.show("soon", "mine", "2026-03-10")
    big_night.wrestler("outsider")
    for show, partner, trainer, message in (("soon", "ada", None, "at least 14 days"), ("big", None, None, "team with"),
                                            ("big", "outsider", None, "team with"), ("big", "ada", "outsider", "trainer")):
        with pytest.raises(cs.CelebrityError, match=message):
            cs.book(big_night.db, _show(big_night, show), "viktor_lanz", "wrestles", partner, trainer)


def _run(small, monkeypatch, bad):
    monkeypatch.setattr(cs, "_botched", lambda *_: bad)
    _book(small)
    seg = show_service.book_match(small.db, "big", "w", ["ada", "bea", "cal"], match_type="handicap",
                                  planned_winner_id="ada")
    small.world.current_game_date = "2026-04-01"
    small.db.flush()
    assert cs.options(small.db, _show(small))["booked"]["training"]["match_booked"] is True
    random.seed(5)
    sim.simulate_show(small.db, _show(small), small.world, small.log)
    small.db.flush()
    return seg, small.db.query(CelebrityAppearanceDB).one()


def test_a_good_showing(big_night, monkeypatch):
    _, row = _run(big_night, monkeypatch, bad=False)
    assert row.status == "appeared" and row.plan["match_id"] and row.plan["skill"] == 82
    assert "earned some respect" in row.outcome["line"] and row.outcome["rating_change"] == 0
    assert row.outcome["attendance_added"] == 10_000 * 0.02 * 3 * 3
    lines = [d for t, d in big_night.logged if t == "celebrity_match"]
    assert lines == ["Viktor Lanz held their own beside Ada, and the crowd loved it."]


def test_an_embarrassing_night(big_night, monkeypatch):
    _, row = _run(big_night, monkeypatch, bad=True)
    assert row.outcome["botched"] is True and row.outcome["rating_change"] == -cs.BOTCH_COST
    assert any("out of their depth" in d for _, d in big_night.logged)


def test_with_no_match_booked_they_only_wave(big_night):
    row = _book(big_night)
    show = _show(big_night)
    show.attendance, show.gate_revenue, show.overall_rating = 3000, 1.0, 3.0
    from models.game_models import GameFederationDB
    out = cs.apply_to_show(big_night.db, show, big_night.db.get(GameFederationDB, "mine"), 10)
    assert "waved from ringside" in out["line"] and out["attendance_added"] == 600 and row.status == "appeared"


@pytest.mark.parametrize("bad,move", [(False, "Celebrity Tag"), (True, "Rescue")])
def test_the_match_tells_it_through_their_partner(bad, move):
    random.seed(3)
    guest = {"name": "Viktor Lanz", "partner_id": "a", "skill": 80, "embarrassed": bad}
    people = [_make_participant("Ada", "a", team=0), _make_participant("Bea", "b", team=1),
              _make_participant("Cal", "c", team=1)]
    spots = MatchSimulator(match_type="handicap", card_position="main_event", guest=guest).simulate(people).spots
    seen = [s for s in spots if s.move_name == move]
    assert seen and all("Viktor Lanz" in s.description for s in seen)
    assert {s.attacker_id for s in spots} <= {"a", "b", "c"}
    assert not any(s.move_name == "Double Team" for s in spots)


def test_over_http(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False)
    small.show("big", "mine", "2026-04-01")
    small.wrestler("ada", "mine")
    small_api.player("me", fed="mine")
    small.db.commit()
    me = small_api.as_user("me")
    me.post("/shows/big/celebrity", {"celebrity": "dex_harlow", "role": "wrestles"}, 409)
    me.post("/shows/big/celebrity", {"celebrity": "dex_harlow", "role": "wrestles", "partner_id": "ada"}, 201)
    training = me.get("/shows/big/celebrity")["booked"]["training"]
    assert training == {"partner": "Ada", "now": 15, "by_show": 45, "match_booked": False, "risk": 0.48}
    assert small.db.query(GameNarrativeLogDB).count() == 0
