"""
Archive tiers and memory for federation history.

Tier 0: Last 4 weeks, full detail (narrative, tick-level)
Tier 1: Last year, match-level
Tier 2: 1-10 years, season-level
Tier 3: 10-100 years, decade-level
Tier 9: Absolute immutables — card dates, attendance, match card and results,
        title holder and changes. Append-only, never contradicted.

A wrestler's compacted months (tier 1) and years (tier 2) live in
``models.memory_models.WrestlerMemoryDB``; see ``game_service.memory_service``.
"""

from __future__ import annotations

from enum import IntEnum
from typing import Dict


class ArchiveTier(IntEnum):
    """Memory/archive tier. Higher = more compressed, longer retention."""
    TIER_0 = 0   # Last 4 weeks, full detail
    TIER_1 = 1   # Last year, match-level
    TIER_2 = 2   # 1-10 years, season-level
    TIER_3 = 3   # 10-100 years, decade-level
    TIER_9 = 9   # Absolute immutables: card dates, attendance, match card/results, title changes


# Time windows for each tier (approximate)
TIER_WINDOWS: Dict[int, str] = {
    0: "4 weeks",
    1: "1 year",
    2: "10 years",
    3: "100 years",
    9: "forever",  # Immutables never expire
}
