"""Named finishers and signatures: in the match log and called by the booth."""

import random

from core_engine import move_names
from core_engine.match_engine import MatchParticipantState, MatchSimulator
from game_service import commentary_service as cs


def test_a_given_finisher_name_is_kept():
    assert move_names.finisher_name("The Last Word", "Ace Kane", "power") == "The Last Word"


def test_fallback_when_unnamed():
    assert move_names.finisher_name(None, "Ace Kane", "power") == "Kane Driver"
    assert move_names.finisher_name("Finisher", "Maria Ortiz", "submission") == "Ortiz Lock"
    assert move_names.finisher_name("  ", "Sky", "aerial") == "Sky Splash"
    assert move_names.finisher_name(None, "Big \"Tank\" Moss", None) == "Moss Bomb"
    assert move_names.finisher_name(None, "", "technical") == "The Plex"


def _ctx():
    return cs._Context(names={"a": "Ace", "b": "Blaze"}, alignments={"a": "face", "b": "heel"},
                       competitors=["a", "b"], winner_id="a", finish_type="pinfall")


def test_the_booth_calls_a_signature_by_name():
    spot = {"attacker": "a", "defender": "b", "move": "Kane Cutter", "move_type": "power", "is_signature": True}
    line = cs._pbp_text(spot, _ctx(), random.Random(1))
    assert "Kane Cutter" in line and ("signature" in line.lower() or "put people away" in line)


def test_the_booth_names_the_finisher_that_won_it():
    spot = {"attacker": "a", "defender": "b", "move": "Kane Driver", "is_finish": True, "is_finisher": True}
    assert cs._pbp_text(spot, _ctx(), random.Random(1)) == "One, two, three! Ace wins! The Kane Driver gets it done!"
    rollup = {"attacker": "a", "defender": "b", "move": "Roll-up", "is_finish": True}
    assert cs._pbp_text(rollup, _ctx(), random.Random(1)) == "One, two, three! Ace wins!"


def test_signature_spots_are_marked_in_the_engine():
    def state(wid, name):
        stats = {k: 70 for k in ("power", "technical", "aerial", "brawling", "submission", "stamina", "toughness",
                                 "speed", "charisma", "psychology", "selling")}
        return MatchParticipantState(wrestler_id=wid, name=name, health=100, momentum=90.0, stats=stats,
                                     finisher_name=f"{name} Driver", signature_moves=[(f"{name} Cutter", 10, "power")])
    random.seed(7)
    result = MatchSimulator(planned_winner_id="a").simulate([state("a", "Ace"), state("b", "Blaze")])
    sigs = [s for s in result.spots if s.is_signature]
    assert sigs and all(s.move_name.endswith("Cutter") for s in sigs)
    assert not any(s.is_signature for s in result.spots if not s.move_name.endswith("Cutter"))
