"""How a referee's habits change a match.

Three kinds of referee:

- strict: spots interference far more often and is quicker to throw the match
  out for it;
- lenient: lets plenty go, so cheating is caught less and rarely ends in a DQ;
- slow_count: counts pins slowly, so covers late in a match turn into more
  near-falls.

No referee (a match off a show, or before rosters existed) changes nothing.
The multipliers scale the engine's existing chances, so a match draws the same
random numbers whoever referees it.
"""

from __future__ import annotations

from typing import Dict, Optional

TRAITS = ("strict", "lenient", "slow_count")
LABELS = {
    "strict": "Strict: catches cheating and disqualifies for it",
    "lenient": "Lenient: lets a lot go",
    "slow_count": "Slow count: more near-falls",
}
_NEUTRAL = {"near_fall": 1.0, "catch": 1.0, "dq": 1.0}
MULTIPLIERS: Dict[str, Dict[str, float]] = {
    "strict": {"near_fall": 1.0, "catch": 1.5, "dq": 1.3},
    "lenient": {"near_fall": 1.0, "catch": 0.5, "dq": 0.6},
    "slow_count": {"near_fall": 1.5, "catch": 1.0, "dq": 1.0},
}


def multipliers(trait: Optional[str]) -> Dict[str, float]:
    return dict(MULTIPLIERS.get(trait or "", _NEUTRAL))


def scaled(chance: float, mult: float) -> float:
    return max(0.0, min(0.95, chance * mult))
