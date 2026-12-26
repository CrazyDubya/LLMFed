"""Retiring a title, and bringing one back.

* **Retire** (the Workshop's Retire button, game_service.custom_roster_service):
  the belt is vacated and disappears from booking. ``close_out`` ends the
  champion's reign in the history as "retired" and notes the day. The
  history stays: the reigns, and the title's page.
* **Bring back:** a retired title returns vacant, under its old name, with its
  history intact, so the next champion continues the same lineage.

A title unified into another isn't retired; it lives on in the one that kept
it (game_service.unification_service), so it can't be brought back here.
Nothing here is random.
"""
from __future__ import annotations

from typing import Dict, List

from sqlalchemy.orm import Session

from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, GameWrestlerDB, WorldDB, WorldNewsDB,
)


class RetirementError(ValueError):
    """A retirement or revival the promotion can't make."""


def _own(db: Session, federation_id: str, title_id: str) -> ChampionshipDB:
    title = db.get(ChampionshipDB, title_id)
    if title is None or title.federation_id != federation_id:
        raise RetirementError("That title isn't at your promotion.")
    return title


def _today(db: Session, title: ChampionshipDB) -> str:
    world = db.get(WorldDB, title.world_id)
    return (world.current_game_date if world else None) or "2026-01-01"


def close_out(db: Session, title: ChampionshipDB, today: str) -> None:
    """Called as a title is retired (game_service.custom_roster_service.retire_title).

    The champion's reign ends in the history as "retired", and the title
    remembers the day, so it can be listed and brought back later.
    """
    reign = db.query(ChampionshipHistoryDB).filter(ChampionshipHistoryDB.championship_id == title.id,
                                                   ChampionshipHistoryDB.reign_end.is_(None)).first()
    if reign is not None:
        reign.reign_end = today
        reign.defenses = title.defenses or 0
        reign.how_lost = "retired"
    title.retired_on = today


def revive(db: Session, federation_id: str, title_id: str) -> Dict:
    title = _own(db, federation_id, title_id)
    if title.is_active:
        raise RetirementError(f"The {title.name} is still in use.")
    if title.unified_into_id:
        raise RetirementError(f"The {title.name} was unified into another title; it lives on there.")
    taken = db.query(ChampionshipDB.id).filter(ChampionshipDB.federation_id == federation_id,
                                               ChampionshipDB.name.ilike(title.name),
                                               ChampionshipDB.is_active.is_(True)).first()
    if taken is not None:
        raise RetirementError(f"Your promotion already has an active title called {title.name}.")
    today = _today(db, title)
    away_since = title.retired_on
    title.is_active = True
    title.retired_on = None
    title.defenses = 0
    db.add(WorldNewsDB(world_id=title.world_id, headline=f"The {title.name} is back"[:200],
                       body=(f"Retired on {away_since}, the" if away_since else "The") + f" {title.name} returns, "
                            "vacant. The next champion joins its history.",
                       category="championship", game_date=today, is_kayfabe=True, source="Title History",
                       related_entities=[title.id]))
    db.flush()
    return {"championship_id": title.id, "name": title.name, "revived_on": today, "retired_on": away_since}


def retired(db: Session, federation_id: str) -> List[Dict]:
    rows = (db.query(ChampionshipDB).filter(ChampionshipDB.federation_id == federation_id,
                                            ChampionshipDB.is_active.is_(False),
                                            ChampionshipDB.unified_into_id.is_(None))
            .order_by(ChampionshipDB.retired_on.desc(), ChampionshipDB.name).all())
    out = []
    for t in rows:
        last = (db.query(ChampionshipHistoryDB, GameWrestlerDB.name)
                .join(GameWrestlerDB, GameWrestlerDB.id == ChampionshipHistoryDB.wrestler_id)
                .filter(ChampionshipHistoryDB.championship_id == t.id)
                .order_by(ChampionshipHistoryDB.reign_start.desc(), ChampionshipHistoryDB.id.desc()).first())
        reigns = db.query(ChampionshipHistoryDB.id).filter(ChampionshipHistoryDB.championship_id == t.id).count()
        out.append({"championship_id": t.id, "name": t.name, "retired_on": t.retired_on, "prestige": t.prestige,
                    "reigns": reigns, "last_champion": last[1] if last else None})
    return out
