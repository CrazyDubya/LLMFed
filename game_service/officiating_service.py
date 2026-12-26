"""Officiating errors: now and then a referee gets a pinfall wrong.

After a match won by pinfall, a referee can have got it wrong (``RATES``: 3%
for most, 5% for a lenient referee, 2% for a strict one):

- fast count: the winning count came too quickly;
- missed pin: earlier in the match the loser had a three-count the referee
  didn't make.

The result stands either way, but it is marked controversial on the match
(``matches.notes["controversy"]``) with a line saying what happened, and the
crowd heat drops a little.

The roll comes from the match's own story (who won, how long it went, the
rating and the number of spots), not from ``random`` or ids, so seeded and
replayed worlds get the same errors and every other match plays out as before.
"""

from __future__ import annotations

import hashlib
import random as _random
from typing import Dict, Optional

RATES = {None: 0.03, "strict": 0.02, "lenient": 0.05, "slow_count": 0.03}
HEAT_COST = 5
KINDS = ("fast_count", "missed_pin")


def _roll(result, names: Dict[str, str]) -> _random.Random:
    story = "|".join([
        names.get(result.winner_id or "", ""), result.finish_type or "", str(result.duration_ticks),
        f"{result.match_rating:.2f}", str(len(result.spots)), *sorted(names.values()),
    ])
    return _random.Random(int.from_bytes(hashlib.sha256(story.encode()).digest()[:8], "big"))


def check(result, names: Dict[str, str], referee_name: Optional[str], referee_trait: Optional[str]) -> Optional[Dict]:
    """Did the referee get this one wrong? Returns the controversy, or None."""
    if result.finish_type != "pinfall" or not result.winner_id:
        return None
    rng = _roll(result, names)
    if rng.random() >= RATES.get(referee_trait, RATES[None]):
        return None
    kind = KINDS[rng.randrange(len(KINDS))]
    winner = names.get(result.winner_id, "The winner")
    loser = next((n for wid, n in names.items() if wid != result.winner_id), "their opponent")
    ref = referee_name or "The referee"
    if kind == "fast_count":
        text = f"Replays show {ref}'s count on {loser} was fast. {winner} keeps the win, but nobody is happy."
    else:
        text = f"{ref} missed {loser}'s three-count on {winner} earlier in the match. The win stands."
    return {"kind": kind, "referee": referee_name, "text": text, "winner_id": result.winner_id}


def apply(match, result, names: Dict[str, str], referee_name: Optional[str], referee_trait: Optional[str]):
    found = check(result, names, referee_name, referee_trait)
    if found is None:
        return None
    match.notes = {**(match.notes or {}), "controversy": found}
    result.crowd_heat = max(0, (result.crowd_heat or 0) - HEAT_COST)
    return found
