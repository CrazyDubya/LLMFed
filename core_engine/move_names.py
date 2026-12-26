"""Names for a wrestler's finisher when nobody gave it one.

The booth and the match log call finishers by name. A wrestler with no
finisher name used to hit "the Finisher". Now an unnamed finisher is named
from the wrestler's last name and the finisher's type ("Kane Driver" for a
power finisher, "Ortiz Lock" for a submission), the same every time. A name
someone gave is always kept.
"""

from __future__ import annotations

from typing import Optional

GENERIC = {"", "finisher", "signature move"}
FINISHER_WORD = {
    "power": "Driver",
    "submission": "Lock",
    "aerial": "Splash",
    "technical": "Plex",
    "brawling": "Bomb",
}
DEFAULT_WORD = "Bomb"


def is_named(name: Optional[str]) -> bool:
    return bool(name) and name.strip().lower() not in GENERIC


def _surname(full_name: Optional[str]) -> str:
    parts = [p for p in (full_name or "").replace('"', " ").split() if p[:1].isalpha()]
    if not parts:
        return "The"
    last = parts[-1]
    return last[:1].upper() + last[1:]


def finisher_name(name: Optional[str], wrestler_name: Optional[str], finisher_type: Optional[str]) -> str:
    """The finisher's own name, or one made from the wrestler's last name and the finisher's type."""
    if is_named(name):
        return name.strip()
    return f"{_surname(wrestler_name)} {FINISHER_WORD.get((finisher_type or '').lower(), DEFAULT_WORD)}"
