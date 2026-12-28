"""The respect handshake: after a feud ends on a blowoff, the two can shake hands.

Within two weeks of the blowoff, while both still work for the promotion, the
promoter can have them shake hands. The crowd loves it:

* both gain popularity and morale;
* their personal rivalry is put to rest;
* no new feud between the two starts for 60 days: not from a hot match, not
  from a controversial finish, not from the promoter's own storyline form.

Done once per feud. Nothing here is random.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Optional

from sqlalchemy.orm import Session

from models.defaults import unless_none
from models.game_models import (
    ContractDB, GameWrestlerDB, StorylineDB, StorylineParticipantDB, WorldDB, WorldNewsDB,
    WrestlerRelationshipDB,
)

WINDOW_DAYS = 14
TRUCE_DAYS = 60
POPULARITY = 3
MORALE = 5


class HandshakeError(ValueError):
    """A handshake the promotion can't book."""


def _days(d: str, n: int) -> str:
    return (date.fromisoformat(d[:10]) + timedelta(days=n)).isoformat()


def _signed(db: Session, wrestler_id: str, federation_id: str) -> bool:
    return db.query(ContractDB.id).filter(ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active",
                                          ContractDB.federation_id == federation_id).first() is not None


def offer(storyline: StorylineDB, today: str) -> Optional[Dict]:
    """Whether a handshake can still follow this feud: its blowoff, and until when."""
    notes = storyline.ai_notes or {}
    blowoff = notes.get("blowoff")
    if storyline.status != "resolved" or not isinstance(blowoff, dict) or notes.get("handshake"):
        return None
    last_day = _days(blowoff.get("date") or today, WINDOW_DAYS)
    if today > last_day:
        return None
    return {"winner_id": blowoff.get("winner_id"), "loser_id": blowoff.get("loser_id"), "until": last_day}


def shake(db: Session, federation_id: str, storyline_id: str) -> Dict:
    sl = db.get(StorylineDB, storyline_id)
    if sl is None or sl.federation_id != federation_id:
        raise HandshakeError("That storyline isn't at your promotion.")
    world = db.get(WorldDB, sl.world_id)
    today = (world.current_game_date if world else None) or "2026-01-01"
    if (sl.ai_notes or {}).get("handshake"):
        raise HandshakeError("They already shook hands.")
    chance = offer(sl, today)
    if chance is None:
        raise HandshakeError("A handshake follows a feud that ended on a match in the last two weeks.")
    people = [db.get(GameWrestlerDB, wid) for wid in (chance["winner_id"], chance["loser_id"])]
    if any(p is None or not p.is_active or not _signed(db, p.id, federation_id) for p in people):
        raise HandshakeError("Both of them have to still work for your promotion.")
    for p in people:
        p.popularity = min(100, unless_none(p.popularity, 50) + POPULARITY)
        p.morale = min(100, unless_none(p.morale, 75) + MORALE)
    a, b = people
    rel = db.query(WrestlerRelationshipDB).filter(
        ((WrestlerRelationshipDB.wrestler1_id == a.id) & (WrestlerRelationshipDB.wrestler2_id == b.id))
        | ((WrestlerRelationshipDB.wrestler1_id == b.id) & (WrestlerRelationshipDB.wrestler2_id == a.id))).first()
    if rel is not None:
        rel.rivalry_heat = 0
    until = _days(today, TRUCE_DAYS)
    sl.ai_notes = {**(sl.ai_notes or {}), "handshake": {"date": today, "until": until}}
    db.add(WorldNewsDB(world_id=sl.world_id, headline=f"RESPECT: {a.name} and {b.name} shake hands"[:200],
                       body=f"After {sl.name}, {a.name} and {b.name} shook hands in front of a roaring crowd.",
                       category="storyline", game_date=today, is_kayfabe=True, source="Ringside",
                       related_entities=[a.id, b.id, sl.id]))
    db.flush()
    return {"storyline_id": sl.id, "date": today, "until": until,
            "wrestlers": [{"id": p.id, "name": p.name, "popularity": p.popularity} for p in people]}


def at_peace(db: Session, a: str, b: str, today: Optional[str]) -> Optional[str]:
    """The last day of a handshake truce between the two, or None if they can feud."""
    if not a or not b or a == b or not today:
        return None
    theirs = {sid for (sid,) in db.query(StorylineParticipantDB.storyline_id).filter(
        StorylineParticipantDB.wrestler_id == a)}
    if not theirs:
        return None
    shared = {sid for (sid,) in db.query(StorylineParticipantDB.storyline_id).filter(
        StorylineParticipantDB.wrestler_id == b, StorylineParticipantDB.storyline_id.in_(theirs))}
    for sl in db.query(StorylineDB).filter(StorylineDB.id.in_(shared), StorylineDB.status == "resolved"):
        pact = (sl.ai_notes or {}).get("handshake")
        if isinstance(pact, dict) and pact.get("until") and pact["until"] >= today[:10]:
            return pact["until"]
    return None
