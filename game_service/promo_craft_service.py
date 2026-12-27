"""Promo craft: talking on the mic slowly makes a wrestler better at it.

Every promo that lands earns craft points; enough points raise charisma by one.
The points needed grow with charisma, so a green talker improves quickly and a
seasoned one barely moves, and nobody passes ``CHARISMA_CAP`` by talking alone.
Nothing here is random: the same promo always earns the same points.
"""
from __future__ import annotations

from typing import Dict, Optional

from sqlalchemy.orm import Session

from game_service import lookups
from models.game_models import WrestlerStatsDB

CHARISMA_CAP = 90
BASE_POINTS_NEEDED = 20
MIN_RATING = 2.5          # A promo below this teaches nothing
BATTLE_WIN_POINTS = 8
BATTLE_DRAW_POINTS = 5
BATTLE_LOSS_POINTS = 3


def points_needed(charisma: int) -> int:
    """Points for the next charisma point: 20 up to 50, then one more per point above."""
    return BASE_POINTS_NEEDED + max(0, int(charisma or 0) - 50)


def points_for_rating(rating: Optional[float]) -> int:
    """Craft points a promo of this star rating (0-5) earns."""
    if rating is None or rating < MIN_RATING:
        return 0
    return int(round((float(rating) - 2.0) * 4))


def add_points(stats: Optional[WrestlerStatsDB], points: int) -> Optional[Dict]:
    """Bank points and raise charisma while they cover the next step."""
    if stats is None or points <= 0:
        return None
    charisma = int(stats.charisma if stats.charisma is not None else 50)
    if charisma >= CHARISMA_CAP:
        stats.promo_xp = 0
        return {"points": 0, "charisma": charisma, "raised": 0, "capped": True}
    banked = int(stats.promo_xp or 0) + points
    raised = 0
    while charisma < CHARISMA_CAP and banked >= points_needed(charisma):
        banked -= points_needed(charisma)
        charisma += 1
        raised += 1
    if charisma >= CHARISMA_CAP:
        banked = 0
    stats.charisma = charisma
    stats.promo_xp = banked
    return {"points": points, "charisma": charisma, "raised": raised, "capped": charisma >= CHARISMA_CAP}


def _stats(db: Session, wrestler_id: Optional[str]) -> Optional[WrestlerStatsDB]:
    if not wrestler_id:
        return None
    return lookups.one(db, WrestlerStatsDB, wrestler_id=wrestler_id)


def after_promo(db: Session, wrestler_id: Optional[str], rating: Optional[float]) -> Optional[Dict]:
    """A show promo is over: the speaker learns from how it went."""
    return add_points(_stats(db, wrestler_id), points_for_rating(rating))


def after_battle(db: Session, winner_id: Optional[str], loser_id: Optional[str],
                 a_id: str, b_id: str) -> Dict[str, Dict]:
    """A promo battle is judged: both speakers learn, the winner most."""
    if winner_id and loser_id:
        awards = {winner_id: BATTLE_WIN_POINTS, loser_id: BATTLE_LOSS_POINTS}
    else:
        awards = {a_id: BATTLE_DRAW_POINTS, b_id: BATTLE_DRAW_POINTS}
    out: Dict[str, Dict] = {}
    for wrestler_id, points in awards.items():
        result = add_points(_stats(db, wrestler_id), points)
        if result:
            out[wrestler_id] = result
    return out


def progress(stats: Optional[WrestlerStatsDB]) -> Optional[Dict]:
    """Where a wrestler stands toward the next charisma point."""
    if stats is None:
        return None
    charisma = int(stats.charisma if stats.charisma is not None else 50)
    return {
        "charisma": charisma,
        "points": int(stats.promo_xp or 0),
        "needed": None if charisma >= CHARISMA_CAP else points_needed(charisma),
        "cap": CHARISMA_CAP,
    }
