"""Repackage a wrestler: a new name and character, and a fresh start with the crowd.

A promoter can repackage a wrestler signed to their promotion: a new ring
name (or the same one), a new alignment and a new archetype. The old
character is retired in the gimmick history under its old name, so careers
and title histories still show who it was. Popularity drifts 30% of the way
toward 50, since the crowd has to get to know the new act, and the first
match the wrestler works on one of the promotion's played shows afterwards
gives a fresh-start pop of 6. The same wrestler can be repackaged once in 90
days. Nothing here draws from ``random``.

The fresh start waits as ``visual_identity["fresh_start"] = "pending"`` on the
new gimmick row until that first match.
"""

from __future__ import annotations

from datetime import date
from typing import Callable, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service import persona_service
from game_service.ticker_query_helpers import get_active_gimmick
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, GimmickHistoryDB, MatchDB, MatchParticipantDB, ShowDB,
    ShowSegmentDB, WorldDB,
)

ALIGNMENTS = ("face", "heel", "tweener")
DRIFT = 0.3
FRESH_START_POP = 6
COOLDOWN_DAYS = 90
NAME_MAX = 60
REPACKAGED = "repackaged by the promotion"
NEW_NAME = "had to give up the name"


class RepackageError(ValueError):
    """A repackage that can't happen."""


def _days(a: Optional[str], b: Optional[str]) -> Optional[int]:
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def become(db: Session, world: WorldDB, wrestler: GameWrestlerDB, name: Optional[str], alignment: str,
           archetype: Optional[str], reason: str, origin: str) -> Dict:
    """Retire who they were and start them again: a new name, a new character and part of the crowd to win back."""
    new_name = " ".join((name or wrestler.name).split())
    if not new_name or len(new_name) > NAME_MAX:
        raise RepackageError(f"The ring name needs 1 to {NAME_MAX} letters.")
    clash = db.query(GameWrestlerDB.id).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.id != wrestler.id,
                                               func.lower(GameWrestlerDB.name) == new_name.lower()).first()
    if clash:
        raise RepackageError("Someone in this world already wrestles under that name.")
    today = world.current_game_date
    current = get_active_gimmick(db, wrestler.id)
    old_name = wrestler.name
    old_archetype = current.archetype if current else None
    if current:
        current.is_active = False
        current.end_date = today
        current.reason_for_change = reason
        current.gimmick_name = current.gimmick_name or old_name
    else:
        db.add(GimmickHistoryDB(wrestler_id=wrestler.id, gimmick_name=old_name, alignment=wrestler.alignment,
                                is_active=False, end_date=today, reason_for_change=reason))
    chosen = archetype or next(a for a in persona_service.ARCHETYPES if a != old_archetype)
    db.add(GimmickHistoryDB(
        wrestler_id=wrestler.id, gimmick_name=new_name, archetype=chosen,
        description=persona_service.ARCHETYPE_DESCRIPTIONS.get(chosen, ""),
        origin_narrative=origin,
        alignment=alignment, voice_style=dict(persona_service.ARCHETYPE_VOICE_STYLES.get(chosen, {})),
        visual_identity={"fresh_start": "pending"}, start_date=today, depth_score=30, effectiveness=50,
        staleness=0, fan_investment=25, is_active=True))
    before = wrestler.popularity or 0
    wrestler.popularity = round(before + (50 - before) * DRIFT)
    wrestler.name = new_name
    wrestler.alignment = alignment
    wrestler.gimmick_changes = (wrestler.gimmick_changes or 0) + 1
    db.flush()
    return {"wrestler_id": wrestler.id, "old_name": old_name, "name": new_name, "alignment": alignment,
            "archetype": chosen, "popularity_before": before, "popularity": wrestler.popularity}


def repackage(db: Session, world: WorldDB, fed: GameFederationDB, wrestler: GameWrestlerDB, *,
              name: Optional[str], alignment: str, archetype: Optional[str],
              log_event: Optional[Callable] = None) -> Dict:
    signed = db.query(ContractDB.id).filter(ContractDB.federation_id == fed.id, ContractDB.wrestler_id == wrestler.id,
                                            ContractDB.status == "active").first()
    if signed is None:
        raise RepackageError("Only a wrestler signed to your promotion can be repackaged.")
    if alignment not in ALIGNMENTS:
        raise RepackageError("Pick face, heel or tweener.")
    if archetype is not None and archetype not in persona_service.ARCHETYPES:
        raise RepackageError("That character type isn't one the game knows.")
    today = world.current_game_date
    last = (db.query(GimmickHistoryDB).filter(GimmickHistoryDB.wrestler_id == wrestler.id,
                                              GimmickHistoryDB.reason_for_change == REPACKAGED)
            .order_by(GimmickHistoryDB.end_date.desc()).first())
    since = _days(last.end_date, today) if last else None
    if since is not None and since < COOLDOWN_DAYS:
        raise RepackageError(f"{wrestler.name} was repackaged {since} days ago; wait {COOLDOWN_DAYS - since} more.")

    done = become(db, world, wrestler, name, alignment, archetype, REPACKAGED, f"Repackaged from {wrestler.name} by {fed.name}.")
    old_name, new_name, chosen = done["old_name"], done["name"], done["archetype"]
    if new_name != old_name:
        from game_service import name_rights_service
        name_rights_service.given(db, world, fed, wrestler)
    if log_event:
        line = (f"{old_name} is now {new_name}" if new_name != old_name else f"{new_name} has a new look")
        log_event("wrestler_repackaged", f"{line}, a {chosen.replace('_', ' ')} {alignment}.", [wrestler.id], 5)
    return done


def on_show(db: Session, show: ShowDB, fed: Optional[GameFederationDB], segments: List[ShowSegmentDB]) -> List[str]:
    """Give the fresh-start pop to repackaged wrestlers in their first match since."""
    if fed is None or fed.is_npc is not False:
        return []
    match_ids = [s.match_id for s in segments if s.segment_type == "match" and s.match_id]
    if not match_ids:
        return []
    ids = {p.wrestler_id for p in db.query(MatchParticipantDB).join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
           .filter(MatchParticipantDB.match_id.in_(match_ids), MatchParticipantDB.role == "competitor",
                   MatchDB.is_completed.is_(True))}
    if not ids:
        return []
    lines = []
    for g in db.query(GimmickHistoryDB).filter(GimmickHistoryDB.wrestler_id.in_(ids), GimmickHistoryDB.is_active.is_(True)):
        if not isinstance(g.visual_identity, dict) or g.visual_identity.get("fresh_start") != "pending":
            continue
        w = db.get(GameWrestlerDB, g.wrestler_id)
        w.popularity = min(100, (w.popularity or 0) + FRESH_START_POP)
        g.visual_identity = {**g.visual_identity, "fresh_start": show.game_date}
        lines.append(f"The crowd took to the new {w.name} (+{FRESH_START_POP} popularity).")
    return lines
