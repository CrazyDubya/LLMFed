"""Booms and slumps: the whole wrestling business rises and falls together.

A world's business cycle is a slow wave over the calendar, the same for every
promotion in it. At the top of a boom attendance and TV money run up to 12%
above normal; at the bottom of a slump, 12% below. The wave's length (600 to
900 days) and where it starts come from the world's seed, so a seeded world
and every branch of it ride the same cycle, and the multiplier on any date is
always the same.

New worlds have the cycle on (``world_config["business_cycle"] = True``);
worlds made before it existed keep it off, so nothing changes for them.
"""
from __future__ import annotations

import math
from datetime import date
from typing import Dict, Optional

from game_service import rng

CONFIG_KEY = "business_cycle"
AMPLITUDE = 0.12
PERIOD_DAYS = (600, 900)
EPOCH = date(2000, 1, 1)
BOOM_AT, SLUMP_AT = 1.06, 0.94


def enabled(world) -> bool:
    config = (getattr(world, "world_config", None) or {}) if world is not None else {}
    return bool(config.get(CONFIG_KEY, False))


def _shape(world) -> tuple:
    seed = rng.world_seed(world)
    if seed is None:
        seed = int.from_bytes(str(getattr(world, "id", "") or "").encode()[:8].ljust(8, b"\0"), "big")
    derived = rng.derive(seed, "business-cycle")
    period = PERIOD_DAYS[0] + derived % (PERIOD_DAYS[1] - PERIOD_DAYS[0] + 1)
    phase = ((derived >> 20) % 3600) / 3600.0 * 2 * math.pi
    return period, phase


def _angle(world, day: str) -> float:
    period, phase = _shape(world)
    days = (date.fromisoformat(day[:10]) - EPOCH).days
    return 2 * math.pi * days / period + phase


def multiplier(world, day: Optional[str]) -> float:
    """Attendance and TV money multiplier on this date: 0.88 to 1.12, or 1.0 with the cycle off."""
    if not enabled(world) or not day:
        return 1.0
    try:
        return round(1.0 + AMPLITUDE * math.sin(_angle(world, day)), 3)
    except ValueError:
        return 1.0


def describe(world, day: Optional[str]) -> Dict:
    """Where the business stands today, for screens."""
    if not enabled(world) or not day:
        return {"enabled": False, "multiplier": 1.0, "phase": "steady", "trend": "flat"}
    m = multiplier(world, day)
    phase = "boom" if m >= BOOM_AT else "slump" if m <= SLUMP_AT else "steady"
    trend = "rising" if math.cos(_angle(world, day)) > 0 else "falling"
    return {"enabled": True, "multiplier": m, "phase": phase, "trend": trend,
            "percent": round((m - 1.0) * 100)}
