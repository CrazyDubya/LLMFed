"""Trouble at the building: one choice between segments of a live night, and every choice costs something."""

import pytest

from game_service import live_show_service as live
from game_service import trouble_service as trouble
from models.game_models import GameWrestlerDB, MatchDB, MatchParticipantDB


@pytest.fixture
def night(small, monkeypatch):
    """A live show, one match in, with trouble due before the second match."""
    small.fed("war", budget=50_000, is_npc=False)
    for wid in ("ana", "bea", "cat", "dee", "eve"):
        small.wrestler(wid, fed="war", gender="female", popularity=90 if wid == "eve" else 50)
    show = small.show("night", "war")
    small.match("m1", ["ana"], ["bea"], show="night", position=1, is_completed=False)
    small.match("m2", ["cat"], ["dee"], show="night", position=2, is_completed=False)
    small.db.flush()
    monkeypatch.setattr(trouble, "_gap", lambda *_a: 1)

    def run(kind):
        kinds = trouble._kinds
        monkeypatch.setattr(trouble, "_kinds", lambda *a: {kind: kinds(*a)[kind]})
        live.start(small.db, small.world, show)
        return live.step(small.db, small.world, show, small.log)

    small.night = show
    small.run = run
    small.answer = lambda choice: live.answer_trouble(small.db, small.world, show, choice)
    small.step = lambda: live.step(small.db, small.world, show, small.log)
    return small


def test_the_show_waits_for_the_choice(night):
    seen = night.run("lights")
    assert seen["trouble"]["kind"] == "lights" and seen["trouble"]["answer"] is None
    with pytest.raises(ValueError, match="needs you"):
        night.step()
    with pytest.raises(ValueError, match="one of the choices"):
        night.answer("charter")
    crowd = seen["crowd"]
    after = night.answer("wait")
    assert after["crowd"] == max(trouble.CROWD_LOW, crowd - 8)
    assert after["trouble"]["result"]
    with pytest.raises(ValueError, match="Nothing needs deciding"):
        night.answer("wait")
    assert night.step()["status"] == "finished"


def test_phone_light_lifts_the_crowd_and_costs_the_match(night, monkeypatch):
    night.run("lights")
    after = night.answer("phones")
    assert after["trouble"]["answer"] == "phones"
    before = []
    settle = trouble.settle

    def watch(db, seg, state, ratings, counted):
        before.append(db.get(MatchDB, seg.match_id).match_rating)
        settle(db, seg, state, ratings, counted)
        assert not counted or ratings[-1] == seg.rating

    monkeypatch.setattr(trouble, "settle", watch)
    night.step()
    assert night.db.get(MatchDB, "m2").match_rating == round(max(0.5, before[-1] - 0.25), 2)


def test_money_fixes_things_if_there_is_any(night):
    night.run("ring")
    fed = night.db.get(trouble.GameFederationDB, "war")
    fed.budget = 100
    with pytest.raises(ValueError, match=r"\$6,000"):
        night.answer("repair")
    fed.budget = 50_000
    night.answer("repair")
    assert fed.budget == 44_000


def test_a_stand_in_takes_the_place_of_whoever_is_stuck(night):
    seen = night.run("stuck")
    assert "Cat is stuck" in seen["trouble"]["line"]
    assert "Eve" in seen["trouble"]["options"][1]["label"]
    night.answer("stand_in")
    people = {p.wrestler_id for p in night.db.query(MatchParticipantDB).filter_by(match_id="m2")}
    assert people == {"eve", "dee"}
    assert night.db.get(MatchDB, "m2").winner_id == "dee"  # Cat was booked to win


def test_a_charter_gets_them_there_tired(night):
    night.run("stuck")
    night.answer("charter")
    assert night.db.get(GameWrestlerDB, "cat").condition == 90


def test_about_one_night_in_five_and_only_once(small, monkeypatch):
    monkeypatch.setattr(trouble, "ODDS", 0.2)
    nights = [trouble._gap(small.world, small.show(f"n{i}", small.fed(f"f{i}").id), 5) for i in range(300)]
    assert 35 <= sum(g is not None for g in nights) <= 85
    assert {g for g in nights if g is not None} <= {1, 2, 3, 4}


def test_a_night_left_unfinished_runs_on(night):
    from game_service.show_simulation_service import simulate_show
    night.run("lights")
    assert simulate_show(night.db, night.night, night.world, night.log)["overall_rating"]
