"""Shared display formatting helpers for game_service."""

from __future__ import annotations

from typing import Optional


def format_usd(
    amount: Optional[float],
    *,
    none_text: Optional[str] = None,
    suffix: str = "",
) -> str:
    """Format a whole-dollar USD amount (e.g. ``$1,250``).

    If ``amount`` is ``None``, returns ``none_text`` when provided; otherwise
    raises ``TypeError`` matching standard numeric formatting.
    """
    if amount is None:
        if none_text is not None:
            return none_text
        raise TypeError("amount must not be None unless none_text is provided")
    return f"${amount:,.0f}{suffix}"
