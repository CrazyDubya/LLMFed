"""Size in the ring: who can lift whom, and what the crowd makes of it.

A lift on someone much heavier can fail: the attacker's back gives out and the bigger
wrestler makes them pay. Strength helps. When the smaller wrestler finally gets them up,
after failing once, it lands harder and the building comes unglued, and a singles match
tells the big-against-small story in its rating. A much taller wrestler's boot and
chokeslam land harder.

The weight difference already changes power, speed and flying for a singles match
(``wrestler_lifecycle_service.calculate_body_modifier``). This adds what the moves
themselves look like, in every kind of match.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

LIFTS = frozenset({
    "Powerbomb", "Suplex", "Bodyslam", "Spinebuster", "Gorilla Press", "Chokeslam", "Military Press Slam",
    "Sidewalk Slam", "Running Powerslam", "Samoan Drop", "Fallaway Slam", "Pop-Up Powerbomb", "Deadlift Suplex",
    "Suplex Combo", "German Suplex", "Backbreaker", "Brainbuster", "Northern Lights Suplex", "T-Bone Suplex",
    "Belly-to-Belly Suplex", "Fisherman Suplex", "Tiger Suplex", "Cobra Clutch Slam", "Bridging German",
})
REACH = frozenset({"Big Boot", "Chokeslam", "Clothesline", "Lariat"})

MISMATCH_KG = 25  # a gap the crowd can see
REACH_CM = 12
REACH_DAMAGE = 1.15
FAIL_BASE, FAIL_PER_KG, FAIL_MAX = 0.25, 0.01, 0.80
BIG_LIFT_DAMAGE = 1.25

FAILED = (
    "{a} tries to get {d} up for the {move}, but there's no lifting them! {d} drops down on top.",
    "{a} hooks {d} for the {move} and can't budge them. {d} swats them away.",
    "{a}'s back gives out going for the {move}. {d} is just too big.",
)
LIFTED = "{a} GETS {d} UP! {move}! Nobody thought it could be done!"


def gap(attacker, defender) -> int:
    """How much heavier the defender is, in kilos."""
    return int((defender.weight_kg or 100) - (attacker.weight_kg or 100))


def fail_chance(attacker, defender) -> float:
    """The chance a lift doesn't come off, from the weight gap and the attacker's strength."""
    over = gap(attacker, defender)
    if over < MISMATCH_KG:
        return 0.0
    strength = (attacker.stats.get("power", 50) - 50) / 125
    return max(0.0, min(FAIL_MAX, FAIL_BASE + (over - MISMATCH_KG) * FAIL_PER_KG - strength))


@dataclass
class SizeStory:
    """What size has done in this match so far."""
    failed: set[tuple[str, str]] = field(default_factory=set)
    big_lifts: int = 0

    def lift(self, attacker, defender, move: str) -> str | None:
        """"failed", "big" (a lift that failed before and now comes off) or None. Rolls only for a mismatch."""
        if move not in LIFTS:
            return None
        chance = fail_chance(attacker, defender)
        if gap(attacker, defender) < MISMATCH_KG:
            return None
        pair = (attacker.wrestler_id, defender.wrestler_id)
        if random.random() < chance:
            self.failed.add(pair)
            return "failed"
        if pair in self.failed:
            self.failed.discard(pair)
            self.big_lifts += 1
            return "big"
        return None


def reach(attacker, defender, move: str) -> float:
    if move in REACH and (attacker.height_cm or 185) - (defender.height_cm or 185) >= REACH_CM:
        return REACH_DAMAGE
    return 1.0


def failed_line(attacker, defender, move: str) -> str:
    return random.choice(FAILED).format(a=attacker.name, d=defender.name, move=move)


def lifted_line(attacker, defender, move: str) -> str:
    return LIFTED.format(a=attacker.name, d=defender.name, move=move)
