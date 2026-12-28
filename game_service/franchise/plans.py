"""The plan for a year. A franchise picks one each January, and it leans every decision until the next."""

from __future__ import annotations

from typing import Any, Dict, Optional

# ``lean`` multiplies how much a factor counts this year (see deciding.weigh).
PLANS: Dict[str, Dict[str, Any]] = {
    "win_now": {"label": "Win now", "gives": {"stars": 0.7, "quality": 0.5, "money": -0.3, "youth": -0.2}, "risk": 0.4,
                "lean": {"stars": 1.6, "quality": 1.3, "youth": 0.6}, "blurb": "Spend on names and big matches."},
    "build": {"label": "Build for later", "gives": {"youth": 0.9, "loyalty": 0.2, "stars": -0.2}, "risk": 0.1,
              "lean": {"youth": 1.8, "loyalty": 1.2, "stars": 0.7}, "blurb": "Train and push young wrestlers."},
    "cut_costs": {"label": "Cut costs", "gives": {"money": 0.8, "loyalty": -0.3, "growth": -0.2}, "risk": 0.05,
                  "lean": {"money": 1.8, "growth": 0.7}, "blurb": "Keep only what pays for itself."},
    "expand": {"label": "Grow the audience", "gives": {"growth": 0.9, "money": -0.3, "tradition": -0.1}, "risk": 0.35,
               "lean": {"growth": 1.8, "money": 0.8}, "blurb": "Cheaper seats, bigger shows, more TV."},
    "best_ring": {"label": "Best in the ring", "gives": {"quality": 0.9, "prestige": 0.4, "stars": -0.1}, "risk": 0.15,
                  "lean": {"quality": 1.8, "prestige": 1.3}, "blurb": "Match quality before everything."},
    "steady": {"label": "Hold steady", "gives": {"tradition": 0.7, "loyalty": 0.4}, "risk": 0.0,
               "lean": {"tradition": 1.5, "loyalty": 1.3}, "blurb": "Look after what's already here."},
}


def current(memory: Optional[Dict[str, Any]], year: int) -> Optional[str]:
    plan = (memory or {}).get("plan") or {}
    return plan.get("key") if plan.get("year") == year and plan.get("key") in PLANS else None


def lean(memory: Optional[Dict[str, Any]], year: int) -> Dict[str, float]:
    key = current(memory, year)
    return PLANS[key]["lean"] if key else {}
