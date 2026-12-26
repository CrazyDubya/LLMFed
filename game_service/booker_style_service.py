"""AI booker styles: how an AI promotion's cards are put together.

Every AI promotion has a ``booking_style`` in its personality (workrate,
entertainment, storyline or hardcore). Those already decide who it pushes.
This groups them into three booker styles that also change the card mix:

* **Purist** (workrate): clean finishes, fewer gimmick matches and
  multi-person matches, no mid-card promo. The wrestling is the show.
* **Sports entertainment** (entertainment, storyline, or none set): the
  standard card the AI has always booked.
* **Chaos** (hardcore): gimmick matches when feuds peak, stipulations on the
  undercard, more triple threats and tag matches, and more count-outs and
  disqualifications.

Only the odds change: each roll is still made once, in the same place, so
a seeded world stays repeatable.
"""
from __future__ import annotations

from typing import Dict

PURIST = "purist"
SPORTS_ENTERTAINMENT = "sports_entertainment"
CHAOS = "chaos"

LABELS = {PURIST: "Purist", SPORTS_ENTERTAINMENT: "Sports entertainment", CHAOS: "Chaos"}
DESCRIPTIONS = {
    PURIST: "Clean finishes and straight wrestling; few gimmicks, no filler promos.",
    SPORTS_ENTERTAINMENT: "A balanced card: storylines, a promo, the odd gimmick match.",
    CHAOS: "Gimmick matches, stipulations and messy finishes all over the card.",
}

FROM_BOOKING_STYLE = {"workrate": PURIST, "hardcore": CHAOS}

# Odds the AI booker uses. Sports entertainment keeps the numbers that
# show_service always had, so its cards are unchanged.
MIX: Dict[str, Dict] = {
    SPORTS_ENTERTAINMENT: {
        "climax_gimmick_rate": 0.50, "tag_rate": 0.30, "triple_threat_rate": 0.15,
        "stipulation_rate": 0.0, "finish_weights": [60, 15, 10, 15], "midcard_promo": True,
    },
    PURIST: {
        "climax_gimmick_rate": 0.20, "tag_rate": 0.30, "triple_threat_rate": 0.05,
        "stipulation_rate": 0.0, "finish_weights": [65, 25, 5, 5], "midcard_promo": False,
    },
    CHAOS: {
        "climax_gimmick_rate": 0.85, "tag_rate": 0.40, "triple_threat_rate": 0.30,
        "stipulation_rate": 0.40, "finish_weights": [45, 10, 20, 25], "midcard_promo": True,
    },
}


def style_for(booking_style) -> str:
    return FROM_BOOKING_STYLE.get(booking_style or "", SPORTS_ENTERTAINMENT)


def style_of(fed) -> str:
    personality = getattr(fed, "ai_personality", None) or {}
    booking_style = personality.get("booking_style") if isinstance(personality, dict) else None
    return style_for(booking_style)


def mix(booking_style) -> Dict:
    return MIX[style_for(booking_style)]


def describe(fed) -> Dict:
    key = style_of(fed)
    return {"key": key, "label": LABELS[key], "description": DESCRIPTIONS[key]}
