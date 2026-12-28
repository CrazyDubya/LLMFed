"""When a step of the day fails: undo that step, carry on, and say so.

A day advance runs many separate steps. One that breaks is rolled back to
where it began, so half its work can't upset the steps after it, and the
world remembers what failed and when. Players see one line in the day's feed
and, for a week, one in What needs you.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import List, Optional

from sqlalchemy.orm import Session

from game_service import lookups
from models.core_models import WorldDB, WorldStateDB

STATE_KEY = "day_problems"
KEEP = 20
SHOW_DAYS = 7


def line(label: str) -> str:
    return f"Part of the day didn't run: {label.lower()}. Everything else did."


def record(db: Session, world_id: str, label: str, error: Exception, game_date: Optional[str]) -> None:
    """Remember a failed step. The error text is for the log and admins, not for players."""
    row = lookups.one(db, WorldStateDB, world_id=world_id, key=STATE_KEY)
    entry = {"date": game_date, "step": label, "error": f"{type(error).__name__}: {error}"[:300]}
    if row is None:
        db.add(WorldStateDB(world_id=world_id, key=STATE_KEY, value=[entry]))
    else:
        row.value = [*(row.value or []), entry][-KEEP:]
    db.flush()


def recent(db: Session, world: WorldDB, days: int = SHOW_DAYS) -> List[dict]:
    """Failed steps of the last week, newest first, one line per step."""
    row = lookups.one(db, WorldStateDB, world_id=world.id, key=STATE_KEY)
    if row is None or not world.current_game_date:
        return []
    since = (date.fromisoformat(world.current_game_date) - timedelta(days=days)).isoformat()
    found: dict = {}
    for entry in reversed(row.value or []):
        if (entry.get("date") or "") <= since:
            continue
        step = found.setdefault(entry["step"], {"step": entry["step"], "date": entry["date"], "times": 0})
        step["times"] += 1
    return list(found.values())
