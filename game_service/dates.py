"""Shared ISO date math helpers for game_service."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional


def days_after(iso_date: str, days: int) -> str:
    """Return the ISO date string ``days`` after ``iso_date``."""
    return (date.fromisoformat(iso_date) + timedelta(days=days)).isoformat()


def days_between(start: str, end: str) -> int:
    """Return the signed day delta ``end - start`` for strict ISO dates."""
    return (date.fromisoformat(end) - date.fromisoformat(start)).days


def days_between_prefix(start: str, end: str) -> int:
    """Return the signed day delta ``end[:10] - start[:10]`` for ISO date/timestamp strings."""
    return (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days


def safe_days_between(start: Optional[str], end: Optional[str]) -> Optional[int]:
    """Return the signed day delta ``end - start``, or ``None`` if either input is missing or invalid."""
    if not start or not end:
        return None
    try:
        return (date.fromisoformat(end) - date.fromisoformat(start)).days
    except (TypeError, ValueError):
        return None


def abs_days_between(start: Optional[str], end: Optional[str], default: int = 0) -> int:
    """Return the absolute day delta between two ISO dates, or ``default`` on invalid/missing input."""
    delta = safe_days_between(start, end)
    return abs(delta) if delta is not None else default
