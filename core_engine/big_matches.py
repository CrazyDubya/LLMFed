"""War Games and the Elimination Chamber: matches where wrestlers come in over time.

Both run on the MatchSimulator's own moves, damage and finishes. What they add
is the order: who comes in when, and (in the Chamber) who goes out when and to
whom. That order lands on the result as ``MatchResult.order``, which the show
page reads back:

``{"kind": "war_games", "advantage": 0 or 1,
   "entries": [{"id", "name", "team", "minute"}, ...]}``

``{"kind": "elimination_chamber",
   "entries": [{"id", "name", "minute", "pod"}, ...],
   "eliminations": [{"id", "name", "by_id", "by_name", "minute", "how"}, ...]}``
"""

from __future__ import annotations

import random
from collections import deque
from typing import Dict, List

from core_engine import match_rules, referees
from core_engine.match_constants import (
    FINISHER_DAMAGE, FINISHER_MOMENTUM_THRESHOLD, MULTI_NEAR_FALL_CHANCE, UPSET_CHANCE,
)
from core_engine.match_engine import MatchParticipantState, MatchResult, MatchSpot

# A fresh body in the ring comes in hot.
ENTRY_MOMENTUM = 12
# Chamber eliminations: a small chance every exchange, more when the one on
# the receiving end is hurt or the one dishing it out has their finisher ready,
# and more again once the match has run long.
ELIMINATION_BASE = 0.05
ELIMINATION_HURT = 0.22
ELIMINATION_FINISHER = 0.15
ELIMINATION_LATE = 0.25
HURT_HEALTH = 50


def _entry_spot(sim, entrant: MatchParticipantState, text: str) -> MatchSpot:
    return MatchSpot(
        tick=sim.tick, attacker_id=entrant.wrestler_id, defender_id=entrant.wrestler_id,
        move_name="Entrance", move_type="entrance", damage=0, description=text, crowd_reaction="pop",
        heat_change=2,
    )


def _exchange(sim, attacker: MatchParticipantState, defender: MatchParticipantState) -> None:
    spot = sim._generate_spot(attacker, defender)
    sim.spots.append(spot)
    sim._apply_spot(spot, attacker, defender)
    if not attacker.finisher_available and attacker.momentum > FINISHER_MOMENTUM_THRESHOLD:
        attacker.finisher_available = True


def _forced_finish(sim, winner: MatchParticipantState, loser: MatchParticipantState) -> MatchSpot:
    """The finish when the clock runs long and nobody has put it away."""
    return MatchSpot(
        tick=sim.tick, attacker_id=winner.wrestler_id, defender_id=loser.wrestler_id,
        move_name=winner.finisher_name, move_type="finisher", damage=FINISHER_DAMAGE, is_finisher=True,
        is_finish=True, finish_type="pinfall", crowd_reaction="The crowd erupts as the match is over!",
        heat_change=5,
        description=(f"Everyone is spent. {winner.name} finds one more {winner.finisher_name} for "
                     f"{loser.name}... ONE... TWO... THREE! It's over!"),
    )


def _length(sim, extra_min: int, extra_max: int, floor: int) -> int:
    low, high = sim.MATCH_LENGTH.get(sim.card_position, (10, 20))
    return max(random.randint(low + extra_min, high + extra_max), floor)


# -- War Games ---------------------------------------------------------------------------------

def _sides(participants: List[MatchParticipantState]) -> Dict[int, List[MatchParticipantState]]:
    teams = [p.team for p in participants]
    if None in teams or len(set(teams)) != 2:
        teams = match_rules.team_numbers("war_games", len(participants))
    ordered = sorted(set(teams), key=teams.index)
    sides: Dict[int, List[MatchParticipantState]] = {0: [], 1: []}
    for p, team in zip(participants, teams):
        side = ordered.index(team)
        p.team = side
        sides[side].append(p)
    return sides


def war_games(sim, participants: List[MatchParticipantState]) -> MatchResult:
    """Two teams in a double cage. One from each side starts; the rest come in one at a time."""
    sides = _sides(participants)
    for p in participants:
        sim._teams[p.wrestler_id] = p.team
    names = {0: " & ".join(p.name for p in sides[0]), 1: " & ".join(p.name for p in sides[1])}
    advantage = random.randint(0, 1)
    other = 1 - advantage

    # Everyone after the two starters, the advantage side first each time.
    queue = deque()
    waiting = {advantage: deque(sides[advantage][1:]), other: deque(sides[other][1:])}
    while waiting[advantage] or waiting[other]:
        for side in (advantage, other):
            if waiting[side]:
                queue.append(waiting[side].popleft())

    in_ring = [sides[0][0], sides[1][0]]
    entries = [{"id": p.wrestler_id, "name": p.name, "team": p.team, "minute": 0} for p in in_ring]
    sim.spots.append(_entry_spot(sim, in_ring[0], (
        f"{in_ring[0].name} and {in_ring[1].name} start it off inside the double cage. "
        f"{names[advantage]} won the advantage.")))
    interval = match_rules.ENTRY_INTERVAL
    target = _length(sim, 6, 10, interval * len(queue) + 6)
    next_entry = interval

    while sim.tick < target + 15:
        sim.tick += 1
        if queue and sim.tick >= next_entry:
            entrant = queue.popleft()
            in_ring.append(entrant)
            entrant.momentum = min(100, entrant.momentum + ENTRY_MOMENTUM)
            entries.append({"id": entrant.wrestler_id, "name": entrant.name, "team": entrant.team,
                            "minute": sim.tick})
            counts = [sum(1 for p in in_ring if p.team == s) for s in (0, 1)]
            text = f"{entrant.name} is in for {names[entrant.team]}! It's {counts[entrant.team]} on {counts[1 - entrant.team]}."
            if not queue:
                text += " Everyone is in. Now it can end."
            sim.spots.append(_entry_spot(sim, entrant, text))
            next_entry += interval
        attacker = random.choice(in_ring)
        defender = random.choice([p for p in in_ring if p.team != attacker.team])
        _exchange(sim, attacker, defender)
        if queue:
            continue  # nobody can win until everyone is in
        if sim.tick > target * 0.6 and random.random() < referees.scaled(MULTI_NEAR_FALL_CHANCE, sim._ref["near_fall"]):
            near_fall = sim._near_fall(attacker, defender)
            if near_fall:
                sim.spots.append(near_fall)
        if sim.tick >= target - 3:
            finish = sim._attempt_finish(attacker, defender)
            if finish:
                sim.spots.append(finish)
                result = sim._build_result(finish, attacker, defender, participants)
                result.order = {"kind": "war_games", "advantage": advantage, "entries": entries}
                return result

    # Time's up and still going: the booked side (or the fresher one) puts it away.
    planned = next((p for p in participants if p.wrestler_id == sim.planned_winner_id), None)
    win_side = planned.team if planned is not None else max(
        (0, 1), key=lambda s: sum(p.health for p in sides[s]) / len(sides[s]))
    winner = planned or max(sides[win_side], key=lambda p: p.momentum)
    loser = min(sides[1 - win_side], key=lambda p: p.health)
    finish = _forced_finish(sim, winner, loser)
    sim.spots.append(finish)
    result = sim._build_result(finish, winner, loser, participants)
    result.order = {"kind": "war_games", "advantage": advantage, "entries": entries}
    return result


# -- Elimination Chamber -------------------------------------------------------------------

def _protected(sim, p: MatchParticipantState) -> bool:
    """The booked winner only goes out on a rare upset."""
    return bool(sim.planned_winner_id) and p.wrestler_id == sim.planned_winner_id and random.random() >= UPSET_CHANCE


def _elimination_spot(sim, attacker: MatchParticipantState, defender: MatchParticipantState,
                      left: int) -> MatchSpot:
    submission = attacker.stats.get("submission", 50) > attacker.stats.get("power", 50) and random.random() < 0.5
    how = "submission" if submission else "pinfall"
    if submission:
        text = f"{attacker.name} locks in the {attacker.finisher_name}! {defender.name} taps and is eliminated!"
    else:
        text = (f"{attacker.name} hits the {attacker.finisher_name} on {defender.name}! ONE... TWO... THREE! "
                f"{defender.name} is eliminated!")
    text += f" {left} left."
    return MatchSpot(
        tick=sim.tick, attacker_id=attacker.wrestler_id, defender_id=defender.wrestler_id,
        move_name=attacker.finisher_name, move_type="finisher", damage=FINISHER_DAMAGE, is_finisher=True,
        finish_type=how, crowd_reaction="pop", heat_change=4, description=text,
    )


def elimination_chamber(sim, participants: List[MatchParticipantState]) -> MatchResult:
    """Two start, four wait in pods that open one at a time, in the order they were booked."""
    active = list(participants[:2])
    pods = deque(participants[2:])
    entries = [{"id": p.wrestler_id, "name": p.name, "minute": 0, "pod": None} for p in active]
    eliminations: List[dict] = []
    sim.spots.append(_entry_spot(sim, active[0], (
        f"{active[0].name} and {active[1].name} start inside the Chamber. "
        f"{len(pods)} more wait in the pods.")))
    interval = match_rules.ENTRY_INTERVAL + 1
    target = _length(sim, 8, 12, interval * len(pods) + 8)
    next_pod = interval

    def order() -> dict:
        return {"kind": "elimination_chamber", "entries": entries, "eliminations": eliminations}

    while sim.tick < target + 25:
        sim.tick += 1
        if pods and (sim.tick >= next_pod or len(active) < 2):
            entrant = pods.popleft()
            active.append(entrant)
            entrant.momentum = min(100, entrant.momentum + ENTRY_MOMENTUM)
            pod = len(participants) - 2 - len(pods)
            entries.append({"id": entrant.wrestler_id, "name": entrant.name, "minute": sim.tick, "pod": pod})
            text = f"Pod {pod} opens and {entrant.name} is out!"
            if not pods:
                text += " Every pod is open."
            sim.spots.append(_entry_spot(sim, entrant, text))
            next_pod = sim.tick + interval
        if len(active) < 2:
            continue
        attacker = random.choice(active)
        defender = random.choice([p for p in active if p is not attacker])
        _exchange(sim, attacker, defender)

        final_two = not pods and len(active) == 2
        if final_two:
            if sim.tick > target * 0.6 and random.random() < referees.scaled(MULTI_NEAR_FALL_CHANCE, sim._ref["near_fall"]):
                near_fall = sim._near_fall(attacker, defender)
                if near_fall:
                    sim.spots.append(near_fall)
            if sim.tick >= target - 3:
                finish = sim._attempt_finish(attacker, defender)
                if finish:
                    sim.spots.append(finish)
                    eliminations.append({"id": defender.wrestler_id, "name": defender.name,
                                         "by_id": attacker.wrestler_id, "by_name": attacker.name,
                                         "minute": sim.tick, "how": finish.finish_type})
                    result = sim._build_result(finish, attacker, defender, participants)
                    result.elimination_order = [e["id"] for e in eliminations[:-1]]
                    result.order = order()
                    return result
            continue

        if sim.tick <= 4:
            continue
        chance = ELIMINATION_BASE
        if defender.health < HURT_HEALTH:
            chance += ELIMINATION_HURT
        if attacker.finisher_available:
            chance += ELIMINATION_FINISHER
        if sim.tick > target:
            chance += ELIMINATION_LATE
        if random.random() >= chance or _protected(sim, defender):
            continue
        active.remove(defender)
        left = len(active) + len(pods)
        spot = _elimination_spot(sim, attacker, defender, left)
        sim.spots.append(spot)
        eliminations.append({"id": defender.wrestler_id, "name": defender.name, "by_id": attacker.wrestler_id,
                             "by_name": attacker.name, "minute": sim.tick, "how": spot.finish_type})
        attacker.finisher_available = False

    # Time's up: open whatever pods are left and settle it.
    active.extend(pods)
    planned = next((p for p in active if p.wrestler_id == sim.planned_winner_id), None)
    winner = planned or max(active, key=lambda p: p.momentum)
    for loser in sorted((p for p in active if p is not winner), key=lambda p: p.health):
        eliminations.append({"id": loser.wrestler_id, "name": loser.name, "by_id": winner.wrestler_id,
                             "by_name": winner.name, "minute": sim.tick, "how": "pinfall"})
    loser = next(p for p in participants if p.wrestler_id == eliminations[-1]["id"])
    finish = _forced_finish(sim, winner, loser)
    sim.spots.append(finish)
    result = sim._build_result(finish, winner, loser, participants)
    result.elimination_order = [e["id"] for e in eliminations[:-1]]
    result.order = order()
    return result


# -- Gauntlet ----------------------------------------------------------------------------------

GAUNTLET_BOUT = (4, 8)        # minutes each fall lasts
GAUNTLET_RECOVERY = 6         # health the runner gets back between falls
GAUNTLET_OPENER_CONTROL = 0.5  # the runner's share of the offence when both are fresh


def _gauntlet_fall_winner(sim, runner: MatchParticipantState, opponent: MatchParticipantState,
                          later_ids: set) -> MatchParticipantState:
    planned = sim.planned_winner_id
    if planned == runner.wrestler_id:
        return opponent if random.random() < UPSET_CHANCE else runner
    if planned == opponent.wrestler_id:
        return opponent
    if planned in later_ids:
        return runner
    share = max(1.0, runner.health) / (max(1.0, runner.health) + max(1.0, opponent.health))
    return runner if random.random() < share else opponent


def gauntlet(sim, participants: List[MatchParticipantState]) -> MatchResult:
    """The first wrestler booked faces everyone else, one at a time, carrying their fatigue from fall to fall."""
    runner, queue = participants[0], deque(participants[1:])
    falls: List[dict] = []
    entries = [{"id": runner.wrestler_id, "name": runner.name, "minute": 0}]
    total = len(queue)

    def order() -> dict:
        return {"kind": "gauntlet", "entries": entries, "eliminations": falls}

    while queue:
        opponent = queue.popleft()
        n = total - len(queue)
        entries.append({"id": opponent.wrestler_id, "name": opponent.name, "minute": sim.tick})
        sim.spots.append(_entry_spot(sim, opponent, (
            f"{opponent.name} is number {n} of {total}. {runner.name} has to go again!" if n > 1
            else f"{runner.name} has to get through {total} in a row. {opponent.name} is first.")))
        bout_end = sim.tick + random.randint(*GAUNTLET_BOUT)
        while sim.tick < bout_end:
            sim.tick += 1
            share = GAUNTLET_OPENER_CONTROL * (runner.health / 100.0) / max(
                0.01, GAUNTLET_OPENER_CONTROL * (runner.health / 100.0)
                + (1 - GAUNTLET_OPENER_CONTROL) * (opponent.health / 100.0))
            if random.random() < share:
                _exchange(sim, runner, opponent)
            else:
                _exchange(sim, opponent, runner)
        later = {p.wrestler_id for p in queue}
        winner = _gauntlet_fall_winner(sim, runner, opponent, later)
        loser = opponent if winner is runner else runner
        last = winner is not runner or not queue
        spot = _elimination_spot(sim, winner, loser, len(queue) if winner is runner else 0)
        if winner is runner and queue:
            spot.description = spot.description.rsplit(" ", 2)[0] + f" {len(queue)} to go."
        falls.append({"id": loser.wrestler_id, "name": loser.name, "by_id": winner.wrestler_id,
                      "by_name": winner.name, "minute": sim.tick, "how": spot.finish_type, "fall": n})
        if last:
            spot.is_finish = True
            if winner is runner:
                spot.description = (f"{runner.name} pins {opponent.name}! That's all {total}. "
                                    f"{runner.name} has survived the gauntlet!")
            else:
                spot.description = (f"{opponent.name} puts {runner.name} away! The gauntlet ends at "
                                    f"number {n} of {total}.")
            sim.spots.append(spot)
            result = sim._build_result(spot, winner, loser, participants)
            result.elimination_order = [f["id"] for f in falls if f["id"] != runner.wrestler_id]
            result.order = order()
            return result
        sim.spots.append(spot)
        runner.health = min(100, runner.health + GAUNTLET_RECOVERY)
        runner.finisher_available = False
    raise AssertionError("unreachable: a gauntlet always ends on its last fall")
