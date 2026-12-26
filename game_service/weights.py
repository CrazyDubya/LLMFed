"""Weight classes: what a wrestler weighs decides their class, and a title's class is its limit.

A lightweight, cruiserweight or middleweight title has an upper limit, and a super
heavyweight title a lower one. A heavyweight title is for anyone, as is one with no class.
"""
from __future__ import annotations

from typing import Dict, Optional

CLASSES = ("lightweight", "cruiserweight", "middleweight", "heavyweight", "super_heavyweight")
UP_TO: Dict[str, int] = {"lightweight": 82, "cruiserweight": 93, "middleweight": 102}  # 180, 205 and 225 lbs
SUPER_FROM = 113  # 250 lbs
# What someone made in the workshop weighs, from the class picked for them
TYPICAL: Dict[str, int] = {"lightweight": 78, "cruiserweight": 88, "middleweight": 98, "heavyweight": 107,
                           "super_heavyweight": 125}
LB = 2.20462


def class_of(weight_kg: int) -> str:
    for name, limit in UP_TO.items():
        if weight_kg <= limit:
            return name
    return "super_heavyweight" if weight_kg >= SUPER_FROM else "heavyweight"


def weight_of(wrestler) -> Optional[int]:
    """In kilos; for someone with no weight on file, what their class usually weighs."""
    weight = getattr(wrestler, "weight_kg", None)
    return int(weight) if weight else TYPICAL.get(getattr(wrestler, "weight_class", None) or "")


def fits(wrestler, championship) -> bool:
    """Is this wrestler inside the title's limit? Whoever holds it already stays champion."""
    limit = getattr(championship, "weight_class", None)
    holder = getattr(championship, "current_holder_id", None)
    if holder is not None and holder == getattr(wrestler, "id", None):
        return True
    weight = weight_of(wrestler)
    if weight is None:
        return True
    if limit in UP_TO:
        return weight <= UP_TO[limit]
    return limit != "super_heavyweight" or weight >= SUPER_FROM


def limit_text(weight_class: Optional[str]) -> Optional[str]:
    """"up to 205 lbs", or None for a title anyone can wrestle for."""
    if weight_class in UP_TO:
        return f"up to {round(UP_TO[weight_class] * LB / 5) * 5} lbs"
    return f"{round(SUPER_FROM * LB / 5) * 5} lbs or more" if weight_class == "super_heavyweight" else None
