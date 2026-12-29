"""Year in motion: who was most popular and which promotion led, week by week.

Every Monday the world writes down its :data:`PEOPLE` most popular wrestlers
and its :data:`PROMOTIONS` most prestigious promotions. A year of that plays
back as a race. One note a year, so a week is a small write; the last
:data:`YEARS` years are kept. Weeks from before this existed aren't there.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import world_notes
from models.core_models import WorldStateDB
from models.game_models import GameFederationDB, GameWrestlerDB, WorldDB

PREFIX = "motion:"
PEOPLE, PROMOTIONS, YEARS = 12, 8, 10


def _key(year: str) -> str:
    return f"{PREFIX}{year}"


def years(db: Session, world_id: str) -> List[str]:
    """The years there's a race for, newest first."""
    keys = db.query(WorldStateDB.key).filter(WorldStateDB.world_id == world_id, WorldStateDB.key.like(f"{PREFIX}%"))
    return sorted((k[len(PREFIX):] for (k,) in keys), reverse=True)


def write_down(db: Session, world: WorldDB, today: str) -> None:
    """This week's leaders. Writing the same week twice keeps one."""
    year = today[:4]
    note = world_notes.load(db, world.id, _key(year)) or {"weeks": [], "names": []}
    people = db.query(GameWrestlerDB.id, GameWrestlerDB.name, GameWrestlerDB.popularity).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True)).order_by(
        GameWrestlerDB.popularity.desc(), GameWrestlerDB.name, GameWrestlerDB.id).limit(PEOPLE).all()
    feds = db.query(GameFederationDB.id, GameFederationDB.name, GameFederationDB.prestige).filter(
        GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True)).order_by(
        GameFederationDB.prestige.desc(), GameFederationDB.name, GameFederationDB.id).limit(PROMOTIONS).all()
    if not people and not feds:
        return
    names = {i: n for i, n in note["names"]}
    names.update({i: n for i, n, _v in [*people, *feds]})
    week = {"date": today, "people": [[i, round(v or 0)] for i, _n, v in people], "promotions": [[i, round(v or 0)] for i, _n, v in feds]}
    note["weeks"] = [w for w in note["weeks"] if w["date"] != today] + [week]
    note["names"] = sorted([i, n] for i, n in names.items())
    world_notes.save(db, world.id, _key(year), note)
    for old in years(db, world.id)[YEARS:]:
        db.query(WorldStateDB).filter_by(world_id=world.id, key=_key(old)).delete()


def read(db: Session, world_id: str, year: Optional[str] = None) -> Dict[str, Any]:
    """One year's race, the newest unless another is asked for."""
    shelf = years(db, world_id)
    wanted = year if year in shelf else (shelf[0] if shelf and year is None else None)
    note = world_notes.load(db, world_id, _key(wanted)) if wanted else {}
    return {"years": shelf, "year": wanted, "weeks": note.get("weeks", []), "names": {i: n for i, n in note.get("names", [])}}
