"""How a promo was spoken: pace and pauses, when somebody said it into the mic.

The browser turns the words into text and counts two things: how long the promo
took, and how many times the speaker stopped for over a second. No sound
reaches the game. A good delivery adds to what the judge gave the words and a
rushed or a stumbling one takes away, by at most :data:`MOST` either way:

- **Pace:** 100 to 175 words a minute sounds like somebody who means it.
- **Pauses:** one for every 20 to 60 words gives a line room to land.

Written promos aren't touched, and nobody has to speak.
"""

from __future__ import annotations

from typing import Tuple

MOST = 0.3
GOOD_PACE, FAIR_PACE = (100, 175), (75, 210)
FEWEST_WORDS = 15


def verdict(words: int, seconds: float, pauses: int) -> Tuple[float, str]:
    """What the delivery is worth, and what the judge says about it."""
    if words < FEWEST_WORDS or seconds <= 0:
        return 0.0, "Too short to judge how it was said."
    pace = words / seconds * 60
    if GOOD_PACE[0] <= pace <= GOOD_PACE[1]:
        worth, said = 0.15, "Good pace"
    elif FAIR_PACE[0] <= pace <= FAIR_PACE[1]:
        worth, said = 0.0, "A little quick" if pace > GOOD_PACE[1] else "A little slow"
    else:
        worth, said = -0.15, "Far too fast" if pace > GOOD_PACE[1] else "It dragged"
    per_pause = words / pauses if pauses else None
    if per_pause is None or per_pause > 60:
        return round(worth, 2), f"{said}, but it never stopped to let a line land."
    if per_pause >= 20:
        return round(worth + 0.15, 2), f"{said}, and the pauses were in the right places."
    return round(worth - 0.15, 2), f"{said}, with too many stops."
