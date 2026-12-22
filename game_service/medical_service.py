"""Medical staff: pay each week and injured wrestlers come back sooner.

The business office picks a level. Each Sunday, every wrestler on the roster
who is out with a real injury (resting or written off TV, not suspended, on
time off or working elsewhere) has their return date brought forward by the
level's days, never past tomorrow.

    none    $0/week      no change (every promotion starts here)
    basic   $2,500/week  1 day sooner per week out (about 14% faster)
    good    $6,000/week  2 days sooner per week out (about 29% faster)
    elite   $12,000/week 3 days sooner per week out (about 43% faster)

Nothing here is random.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List

from sqlalchemy.orm import Session

from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB

LEVELS: Dict[str, Dict[str, float]] = {
    "none": {"weekly": 0.0, "days": 0},
    "basic": {"weekly": 2500.0, "days": 1},
    "good": {"weekly": 6000.0, "days": 2},
    "elite": {"weekly": 12000.0, "days": 3},
}
DEFAULT = "none"
HEALING_PLANS = (None, "rest", "written_off")


def level_of(office) -> str:
    value = getattr(office, "medical_level", None) or DEFAULT
    return value if value in LEVELS else DEFAULT


def weekly_cost(office) -> float:
    return LEVELS[level_of(office)]["weekly"] if office is not None else 0.0


def _shift(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def treat(db: Session, fed: GameFederationDB, office, game_date: str) -> List[Dict]:
    """Bring forward return dates for the promotion's injured. Returns what moved."""
    days = int(LEVELS[level_of(office)]["days"]) if office is not None else 0
    if not days:
        return []
    tomorrow = _shift(game_date, 1)
    injured = (db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id)
               .filter(ContractDB.federation_id == fed.id, ContractDB.status == "active",
                       GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.is_(True),
                       GameWrestlerDB.injury_return_date.isnot(None))
               .distinct().order_by(GameWrestlerDB.id).all())
    moved = []
    for w in injured:
        plan = (w.injury or {}).get("plan")
        if plan not in HEALING_PLANS or w.injury_return_date <= tomorrow:
            continue
        new_date = max(tomorrow, _shift(w.injury_return_date, -days))
        moved.append({"wrestler_id": w.id, "from": w.injury_return_date, "to": new_date})
        w.injury_return_date = new_date
    return moved
