"""Title unification and splits.

Unification: two champions in the same promotion meet one on one with both
belts on the line. The match is booked as a title match for the title that
stays (``championship_id``) with the other title named as the one it unifies
with. When it ends with a winner, the winner holds the kept title (the usual
title change or defense), the other title's reign ends, and that title is
retired as unified into the kept one. Its history isn't lost: the kept
title's lineage shows both, each reign marked with the title it was won as.
The kept title takes the higher prestige of the two, plus a little. A draw
or no contest unifies nothing.

Split: a promotion can bring a unified title's line back out, or carve a new
title from any of its titles. The new title starts vacant, with its parent
noted, and prestige a step below the parent's.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import touring_title_service
from models.defaults import unless_none
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, GameNarrativeLogDB, GameWrestlerDB, MatchDB, MatchParticipantDB,
)

UNIFY_PRESTIGE_BONUS = 5
SPLIT_PRESTIGE_DROP = 15
MIN_SPLIT_PRESTIGE = 30


class UnificationError(ValueError):
    pass


def _competitors(db: Session, match: MatchDB) -> List[str]:
    return [p.wrestler_id for p in db.query(MatchParticipantDB).filter(
        MatchParticipantDB.match_id == match.id, MatchParticipantDB.role == "competitor")]


def attach(db: Session, match: MatchDB, unify_id: str) -> Dict:
    """Mark a booked title match as a unification with a second title."""
    if match.is_completed:
        raise UnificationError("That match has already happened.")
    if not (match.is_title_match and match.championship_id):
        raise UnificationError("A unification has to be booked as a title match.")
    if match.match_type != "singles":
        raise UnificationError("A unification is one champion against the other, in a singles match.")
    keep, other = db.get(ChampionshipDB, match.championship_id), db.get(ChampionshipDB, unify_id)
    if other is None or keep is None or other.world_id != match.world_id:
        raise UnificationError("Championship not found")
    if other.id == keep.id:
        raise UnificationError("Pick a different title to unify with.")
    if other.federation_id != keep.federation_id:
        raise UnificationError("Both titles must belong to the same promotion.")
    if not other.is_active or other.unified_into_id:
        raise UnificationError(f"The {other.name} isn't active.")
    if bool(other.is_tag_team) != bool(keep.is_tag_team):
        raise UnificationError("A tag title can only unify with another tag title.")
    if not keep.current_holder_id or not other.current_holder_id:
        raise UnificationError("Both titles need a champion to unify them.")
    if set(_competitors(db, match)) != {keep.current_holder_id, other.current_holder_id}:
        raise UnificationError("The two champions have to be the two wrestlers in the match.")
    for shared in (keep, other):
        touring_title_service.check_free(db, shared, "unify")
    match.notes = {**(match.notes or {}), "unify_with": other.id}
    return {"keep": keep.id, "retire": other.id}


def settle(db: Session, match: MatchDB, game_date: str) -> Optional[Dict]:
    """After the match: retire the other title into the kept one, if someone won."""
    other_id = (match.notes or {}).get("unify_with")
    if not other_id or not match.winner_id or not match.championship_id:
        return None
    keep, other = db.get(ChampionshipDB, match.championship_id), db.get(ChampionshipDB, other_id)
    if keep is None or other is None or not other.is_active:
        return None
    reign = db.query(ChampionshipHistoryDB).filter(
        ChampionshipHistoryDB.championship_id == other.id, ChampionshipHistoryDB.reign_end.is_(None)).first()
    if reign is not None:
        reign.reign_end = game_date
        reign.defenses = other.defenses or 0
        reign.how_lost = "unified"
    keep.prestige = min(100, max(unless_none(keep.prestige, 50), unless_none(other.prestige, 50)) + UNIFY_PRESTIGE_BONUS)
    other.current_holder_id = None
    other.current_holder2_id = None
    other.current_holder_team_id = None
    other.current_reign_start = None
    other.is_active = False
    other.unified_into_id = keep.id
    winner = db.get(GameWrestlerDB, match.winner_id)
    db.add(GameNarrativeLogDB(
        world_id=match.world_id, game_date=game_date, tick=0, event_type="title_unified",
        description=f"{winner.name if winner else 'The winner'} unifies the {keep.name} and the {other.name}.",
        involved_entities=[match.winner_id, keep.id, other.id], importance=9))
    result = {"kept": keep.id, "kept_name": keep.name, "retired": other.id, "retired_name": other.name}
    match.notes = {**(match.notes or {}), "unified": result}
    db.flush()
    return result


def _absorbed(db: Session, title_id: str, seen: set) -> List[ChampionshipDB]:
    out = []
    for t in db.query(ChampionshipDB).filter(ChampionshipDB.unified_into_id == title_id).order_by(ChampionshipDB.name):
        if t.id in seen:
            continue
        seen.add(t.id)
        out.append(t)
        out.extend(_absorbed(db, t.id, seen))
    return out


def lineage(db: Session, title: ChampionshipDB) -> Dict:
    """Every reign of this title and of the titles unified into it, oldest first."""
    titles = [title] + _absorbed(db, title.id, {title.id})
    names = {t.id: t.name for t in titles}
    rows = (db.query(ChampionshipHistoryDB, GameWrestlerDB)
            .join(GameWrestlerDB, GameWrestlerDB.id == ChampionshipHistoryDB.wrestler_id)
            .filter(ChampionshipHistoryDB.championship_id.in_(list(names)))
            .order_by(ChampionshipHistoryDB.reign_start, ChampionshipHistoryDB.id).all())
    parent = db.get(ChampionshipDB, title.parent_id) if title.parent_id else None
    return {
        "championship_id": title.id, "name": title.name,
        "unified_from": [{"championship_id": t.id, "name": t.name} for t in titles[1:]],
        "split_from": {"championship_id": parent.id, "name": parent.name} if parent else None,
        "reigns": [{"wrestler_id": w.id, "wrestler": w.name, "title": names[h.championship_id],
                    "championship_id": h.championship_id, "reign_start": h.reign_start, "reign_end": h.reign_end,
                    "defenses": h.defenses or 0, "how_lost": h.how_lost} for h, w in rows],
    }


def split(db: Session, federation_id: str, title_id: str, name: str) -> ChampionshipDB:
    """A new, vacant title carved from an existing one, its parent noted."""
    parent = db.get(ChampionshipDB, title_id)
    if parent is None or parent.federation_id != federation_id:
        raise UnificationError("That title isn't at your promotion.")
    name = (name or "").strip()
    if not 3 <= len(name) <= 100:
        raise UnificationError("A title name is 3 to 100 characters.")
    taken = db.query(ChampionshipDB.id).filter(ChampionshipDB.federation_id == federation_id,
                                               ChampionshipDB.name.ilike(name),
                                               ChampionshipDB.is_active.is_(True)).first()
    if taken is not None:
        raise UnificationError("Your promotion already has an active title by that name.")
    child = ChampionshipDB(world_id=parent.world_id, federation_id=federation_id, name=name,
                           prestige=max(MIN_SPLIT_PRESTIGE, unless_none(parent.prestige, 50) - SPLIT_PRESTIGE_DROP),
                           weight_class=parent.weight_class, division=parent.division, brand_id=parent.brand_id,
                           is_tag_team=parent.is_tag_team, is_active=True, parent_id=parent.id, defenses=0)
    db.add(child)
    db.flush()
    return child
