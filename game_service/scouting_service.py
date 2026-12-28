"""Scouting uncertainty: a prospect's stats are a range until someone goes and looks.

For a shortlisted prospect a promotion sees each stat as a range that always
contains the true value. Scouting narrows it, one level at a time, at a cost
from the promotion's budget:

    level 0  +/-15 (about a 30-point window)
    level 1  +/-10
    level 2  +/-5
    level 3  the exact number

Where the true value sits in the window is fixed per promotion, wrestler and
stat, so a range never jumps around between looks and never gives the value
away by sitting centred on it. A promotion's own wrestlers are always exact.
Nothing here is random.
"""
from __future__ import annotations

import hashlib
from typing import Dict, Optional

from sqlalchemy.orm import Session

from models.game_models import GameFederationDB, GameWrestlerDB, ScoutingShortlistEntryDB, WrestlerStatsDB
from models.ids import stable_key

STATS = ("power", "speed", "technical", "aerial", "brawling", "submission", "stamina", "toughness",
         "charisma", "mic_skill", "psychology")
RING = ("power", "speed", "technical", "aerial", "brawling", "submission", "stamina", "toughness")
HALF_WIDTH = {0: 15, 1: 10, 2: 5, 3: 0}
MAX_LEVEL = 3
SCOUT_COST = 2500.0


class ScoutingError(ValueError):
    pass


def _shift(federation_id: str, wrestler_id: str, stat: str, half: int) -> int:
    """Where in the window the true value sits: a fixed offset in [-half/2, half/2]."""
    if half <= 0:
        return 0
    digest = hashlib.sha256(f"{stable_key(federation_id)}:{stable_key(wrestler_id)}:{stat}".encode()).digest()
    span = half // 2
    return (int.from_bytes(digest[:4], "big") % (2 * span + 1)) - span


def stat_range(true: int, half: int, shift: int) -> Dict[str, int]:
    low = max(0, true - half + shift)
    high = min(100, true + half + shift)
    return {"low": min(low, true), "high": max(high, true)}


def report(federation_id: str, wrestler_id: str, stats: Optional[WrestlerStatsDB], level: int) -> Dict:
    level = max(0, min(MAX_LEVEL, int(level or 0)))
    half = HALF_WIDTH[level]
    out: Dict[str, Dict[str, int]] = {}
    for stat in STATS:
        value = getattr(stats, stat, None) if stats is not None else None
        true = int(value) if value is not None else 50
        out[stat] = stat_range(true, half, _shift(federation_id, wrestler_id, stat, half))
    ring = {"low": round(sum(out[s]["low"] for s in RING) / len(RING)),
            "high": round(sum(out[s]["high"] for s in RING) / len(RING))}
    return {"level": level, "max_level": MAX_LEVEL, "exact": level >= MAX_LEVEL, "stats": out, "ring": ring,
            "next_cost": None if level >= MAX_LEVEL else SCOUT_COST}


def report_for(db: Session, federation_id: str, wrestler_id: str) -> Dict:
    entry = db.query(ScoutingShortlistEntryDB).filter_by(federation_id=federation_id, wrestler_id=wrestler_id).first()
    stats = db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id == wrestler_id).first()
    return report(federation_id, wrestler_id, stats, entry.scout_level if entry else 0)


def scout(db: Session, fed: GameFederationDB, wrestler: GameWrestlerDB) -> Dict:
    """Send someone to look: one level closer, paid from the budget."""
    entry = db.query(ScoutingShortlistEntryDB).filter_by(federation_id=fed.id, wrestler_id=wrestler.id).first()
    if entry is None:
        raise ScoutingError("Put them on the shortlist first.")
    if (entry.scout_level or 0) >= MAX_LEVEL:
        raise ScoutingError(f"{wrestler.name} is already fully scouted.")
    if (fed.budget or 0) < SCOUT_COST:
        raise ScoutingError(f"Scouting costs ${SCOUT_COST:,.0f} and the budget can't cover it.")
    fed.budget = (fed.budget or 0) - SCOUT_COST
    entry.scout_level = (entry.scout_level or 0) + 1
    db.flush()
    return report_for(db, fed.id, wrestler.id)
