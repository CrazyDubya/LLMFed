"""Eight moves each: worked out from what they're good at until somebody changes them, and used in matches."""

import random
from collections import Counter

import pytest

from core_engine.match_data import MOVES
from core_engine.match_db_integration import simulate_match_from_db
from core_engine.match_engine import MatchParticipantState, MatchSimulator
from game_service import moveset_service as ms
from models.game_models import WrestlerStatsDB

LOCKS = [m[0] for m in MOVES["submission"]][:8]


def _set(names=LOCKS):
    return [{"move": n, "name": f"The {n}"} for n in names]


def test_the_usual_set_follows_their_skills_and_never_changes_by_itself(small):
    small.wrestler("strong", stats={"power": 95, "technical": 20, "aerial": 20, "brawling": 40, "submission": 20})
    stats = small.db.query(WrestlerStatsDB).filter_by(wrestler_id="strong").one()
    state = random.getstate()
    moves = ms.usual("strong", stats)
    assert random.getstate() == state
    assert moves == ms.usual("strong", stats)
    assert len(moves) == ms.SIZE == len({m[1] for m in moves})
    assert Counter(k for _n, _b, k in moves).most_common(1)[0][0] == "power"
    assert moves != ms.usual("other", stats)


def test_matches_use_the_eight_and_their_names(small):
    for wid in ("a", "b"):
        small.wrestler(wid, stats={"submission": 60})
    ms.change(small.db, small.db.get(ms.GameWrestlerDB, "a"), _set())
    used = Counter()
    for n in range(6):
        match = small.match(f"m{n}", [], ["a", "b"], is_completed=False)
        random.seed(n)
        result = simulate_match_from_db(small.db, match, "2026-03-02")
        used.update(s.move_name for s in result.spots if s.attacker_id == "a")
    plain = {m[0] for kind in MOVES.values() for m in kind}
    assert {f"The {n}" for n in LOCKS} & set(used)
    # Nothing from the shared list under its own name, except what a stipulation or their usual hold brings.
    assert not (plain - set(LOCKS)) & {m for m, count in used.items() if count > 1}


def test_a_renamed_lift_is_still_a_lift(monkeypatch):
    small_one = MatchParticipantState("a", "Ana", weight_kg=60, moves=[("The Elevator", "Powerbomb", "power")])
    big_one = MatchParticipantState("b", "Bull", weight_kg=180)
    asked = []
    sim = MatchSimulator()
    monkeypatch.setattr(sim.size, "lift", lambda _a, _d, move: asked.append(move))
    random.seed(4)
    names = {sim._generate_spot(small_one, big_one).move_name for _ in range(40)}
    assert set(asked) == {"Powerbomb"}
    assert "The Elevator" in names


def test_who_may_change_them_and_what_is_refused(small_api):
    small = small_api.small
    small.fed("war", is_npc=False)
    small.fed("rival", is_npc=False)
    small.wrestler("vic", fed="war")
    small.wrestler("played", fed="war", is_npc=False)
    small_api.player("boss", fed="war")
    small_api.player("other", fed="rival")
    small_api.player("star", wrestler="played")
    small.db.commit()

    small_api.as_user("other")
    seen = small_api.get("/wrestlers/vic/moves")
    assert len(seen["moves"]) == 8 and not seen["can_change"] and seen["choices"] == {}
    small_api.put("/wrestlers/vic/moves", {"moves": _set()}, status=403)

    small_api.as_user("boss")
    assert small_api.get("/wrestlers/vic/moves")["can_change"]
    small_api.put("/wrestlers/played/moves", {"moves": _set()}, status=403)
    for bad in (_set(LOCKS[:7]), _set(LOCKS[:7] + LOCKS[:1]), _set(LOCKS[:7] + ["Laser Eyes"]),
                [{**m, "name": "Same"} for m in _set()], [{**m, "name": m["move"] + "!" * 40} for m in _set()]):
        small_api.put("/wrestlers/vic/moves", {"moves": bad}, status=409)
    done = small_api.put("/wrestlers/vic/moves", {"moves": _set()})
    assert done["own"] and done["moves"][0] == {"name": f"The {LOCKS[0]}", "move": LOCKS[0], "kind": "submission"}
    assert not small_api.put("/wrestlers/vic/moves", {})["own"]

    small_api.as_user("star")
    assert small_api.put("/wrestlers/played/moves", {"moves": _set()})["own"]


@pytest.mark.parametrize("seed", range(3))
def test_the_usual_sets_leave_match_quality_where_it_was(seed):
    """Same two wrestlers with and without sets: the average match stays within a fifth of a star."""
    class Stats:
        power, technical, aerial, brawling, submission = 70, 55, 40, 65, 45

    def night(moves):
        total = 0.0
        for n in range(150):
            random.seed(seed * 1000 + n)
            pair = [MatchParticipantState(w, w, stats={k: getattr(Stats, k) for k in ms.KINDS}, moves=ms.usual(w, Stats) if moves else [])
                    for w in ("a", "b")]
            total += MatchSimulator().simulate(pair).match_rating
        return total / 150

    assert abs(night(True) - night(False)) < 0.2
