"""Controversy memory: a bad call is remembered, not forgotten after the bell.

When a referee gets a pinfall wrong (game_service.officiating_service marks it
on ``matches.notes["controversy"]``), the show's end follows it up once:

* **Press:** one news item asks whether the loser was robbed.
* **Rematch:** in a one-on-one match between two wrestlers of the show's own
  promotion, a rematch feud starts ("Unfinished business"), unless the two
  are already in a storyline together. The AI books storyline matches, so its
  promotions run the rematch; a player sees it among their feuds.

The follow-up is marked on the match so it never happens twice. Nothing here
uses random numbers.
"""
from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from game_service import record_book, respect_service
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, StorylineDB,
    StorylineParticipantDB, WorldNewsDB,
)

REMATCH_HEAT = 45
OPEN = ("brewing", "active", "climax")


def _already_feuding(db: Session, a: str, b: str) -> bool:
    mine = {sid for (sid,) in db.query(StorylineParticipantDB.storyline_id).join(
        StorylineDB, StorylineDB.id == StorylineParticipantDB.storyline_id).filter(
        StorylineParticipantDB.wrestler_id == a, StorylineDB.status.in_(OPEN))}
    if not mine:
        return False
    return db.query(StorylineParticipantDB).filter(
        StorylineParticipantDB.wrestler_id == b, StorylineParticipantDB.storyline_id.in_(mine)).first() is not None


def _signed_with(db: Session, wrestler_id: str, federation_id: str) -> bool:
    return db.query(ContractDB.id).filter(ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active",
                                          ContractDB.federation_id == federation_id).first() is not None


def follow_up(db: Session, show: ShowDB, match: MatchDB) -> Optional[str]:
    notes = match.notes if isinstance(match.notes, dict) else {}
    found = notes.get("controversy")
    if not isinstance(found, dict) or found.get("followed_up"):
        return None
    people = [wid for (wid,) in db.query(MatchParticipantDB.wrestler_id).filter(
        MatchParticipantDB.match_id == match.id, MatchParticipantDB.role.notin_(record_book.NOT_WRESTLING))
        .order_by(MatchParticipantDB.wrestler_id)]
    winner_id = found.get("winner_id")
    losers = [wid for wid in people if wid != winner_id]
    winner = db.get(GameWrestlerDB, winner_id) if winner_id else None
    loser = db.get(GameWrestlerDB, losers[0]) if len(losers) == 1 else None
    rematch = None
    if winner is not None and loser is not None and len(people) == 2 \
            and _signed_with(db, winner.id, show.federation_id) and _signed_with(db, loser.id, show.federation_id) \
            and not _already_feuding(db, winner.id, loser.id) \
            and not respect_service.at_peace(db, winner.id, loser.id, show.game_date):
        rematch = StorylineDB(
            world_id=show.world_id, federation_id=show.federation_id,
            name=f"Unfinished business: {loser.name} vs {winner.name}"[:200], storyline_type="feud",
            status="brewing", heat=REMATCH_HEAT, start_date=show.game_date, kayfabe_level=100,
            description=f"{found.get('text', 'A disputed finish')} {loser.name} wants the rematch.",
        )
        db.add(rematch)
        db.flush()
        db.add(StorylineParticipantDB(storyline_id=rematch.id, wrestler_id=loser.id, role="protagonist",
                                      joined_date=show.game_date))
        db.add(StorylineParticipantDB(storyline_id=rematch.id, wrestler_id=winner.id, role="antagonist",
                                      joined_date=show.game_date))
    who = loser.name if loser is not None else "the losing side"
    body = found.get("text") or "The finish is in dispute."
    if rematch is not None:
        body += f" {who} is demanding a rematch."
    db.add(WorldNewsDB(world_id=show.world_id, headline=f"CONTROVERSY: Was {who} robbed at {show.name}?"[:200],
                       body=body, category="controversy", game_date=show.game_date, is_kayfabe=True,
                       source="Press", related_entities=[w for w in (winner_id, loser.id if loser else None) if w]))
    match.notes = {**notes, "controversy": {**found, "followed_up": show.game_date,
                                            "rematch_storyline_id": rematch.id if rematch else None}}
    return f"Questions over the finish of {match.match_type.replace('_', ' ')} at {show.name}" + (
        f"; {who} wants a rematch." if rematch is not None else ".")


def on_show(db: Session, show: ShowDB, fed: Optional[GameFederationDB], segments) -> List[str]:
    match_ids = [s.match_id for s in segments if s.segment_type == "match" and s.match_id]
    if not match_ids:
        return []
    lines = []
    for match in db.query(MatchDB).filter(MatchDB.id.in_(match_ids)).order_by(MatchDB.id):
        line = follow_up(db, show, match)
        if line:
            lines.append(line)
    if lines:
        db.flush()
    return lines
