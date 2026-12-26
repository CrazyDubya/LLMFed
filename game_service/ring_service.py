"""Choose your ring: a promotion wrestles in a standard, a small, a big or a six-sided ring.

Each ring suits some ways of wrestling and gets in the way of others, for
everybody in it, yours or theirs. It nudges what people can do on the night
(:data:`RINGS`), never their real skills. A promotion can change its ring once
every :data:`WAIT_DAYS` days, for :data:`COST`. AI promotions keep the
standard one. The choice is a per-world note.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import world_notes
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB, WrestlerStatsDB

KEY = "rings"
STANDARD = "standard"
COST, WAIT_DAYS = 10_000.0, 91

RINGS: Dict[str, Dict[str, Any]] = {
    STANDARD: {"label": "Standard ring", "about": "Suits everybody the same.", "stats": {}},
    "small": {"label": "Small ring", "about": "No room to run. Good for brawlers and big men, bad for anybody who flies.",
              "stats": {"power": 1.08, "brawling": 1.08, "aerial": 0.88, "speed": 0.94}},
    "big": {"label": "Big ring", "about": "Room to run. Good for the quick and the fit, bad for brawlers.",
            "stats": {"speed": 1.08, "stamina": 1.05, "aerial": 1.05, "power": 0.95, "brawling": 0.9}},
    "six_sided": {"label": "Six-sided ring", "about": "More ropes to jump off and hard corners. Good for flyers and technicians, bad for power.",
                  "stats": {"aerial": 1.1, "technical": 1.05, "power": 0.92, "brawling": 0.95}},
}


class RingError(ValueError):
    """Can't be done; the text says why."""


def ring_of(db: Session, world_id: str, federation_id: str) -> str:
    kind = str((world_notes.load(db, world_id, KEY).get(federation_id) or {}).get("kind"))
    return kind if kind in RINGS else STANDARD


def multipliers(kind: Optional[str]) -> Dict[str, float]:
    return RINGS.get(kind or STANDARD, RINGS[STANDARD])["stats"]


def _may_change(row: Dict[str, Any], today: str) -> Optional[str]:
    """The first day the ring can change again, or None if it can now."""
    if not row.get("since"):
        return None
    again = (date.fromisoformat(row["since"]) + timedelta(days=WAIT_DAYS)).isoformat()
    return again if again > today else None


def choose(db: Session, world: WorldDB, fed: GameFederationDB, kind: str) -> None:
    rings = world_notes.load(db, world.id, KEY)
    row = dict(rings.get(fed.id) or {})
    if kind not in RINGS:
        raise RingError("There's no ring like that.")
    if kind == ring_of(db, world.id, fed.id):
        raise RingError("That's the ring you have.")
    wait = _may_change(row, world.current_game_date)
    if wait:
        raise RingError(f"The crew has only just learned this one. You can change it from {wait}.")
    if (fed.budget or 0) < COST:
        raise RingError(f"A new ring costs ${COST:,.0f}.")
    fed.budget -= COST
    rings[fed.id] = {"kind": kind, "since": world.current_game_date}
    world_notes.save(db, world.id, KEY, rings)


def _gain(stats: WrestlerStatsDB, mods: Dict[str, float]) -> float:
    return sum((getattr(stats, name) or 0) * (m - 1) for name, m in mods.items())


def view(db: Session, world: WorldDB, federation_id: str) -> Dict[str, Any]:
    """The rings, with who on your roster each would help and hurt most."""
    rows = db.query(GameWrestlerDB.name, WrestlerStatsDB).join(WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.world_id == world.id, ContractDB.federation_id == federation_id, ContractDB.status == "active").all()
    out: List[Dict[str, Any]] = []
    for kind, ring in RINGS.items():
        gains = sorted(((round(_gain(s, ring["stats"]), 1), name) for name, s in rows), key=lambda g: (-g[0], g[1]))
        out.append({"id": kind, "label": ring["label"], "about": ring["about"],
                    "helps": [n for g, n in gains if g > 1][:3], "hurts": [n for g, n in reversed(gains) if g < -1][:3],
                    "better_for": sum(1 for g, _n in gains if g > 1), "worse_for": sum(1 for g, _n in gains if g < -1)})
    row = world_notes.load(db, world.id, KEY).get(federation_id) or {}
    return {"ring": ring_of(db, world.id, federation_id), "rings": out, "cost": COST, "roster": len(rows),
            "again": _may_change(row, world.current_game_date)}
