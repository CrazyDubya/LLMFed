"""Kickoff pre-show: one or two free matches before a pay-per-view.

A promoter can mark up to two matches on a pay-per-view card as the kickoff.
They go to the front of the card and air free before the paid show, so:

* they don't count toward the show's star rating (that is the paid card);
* a good kickoff sells the show: their average rating adds up to 5% to PPV
  buys, nothing at 2.5 stars or less, the full 5% at 5 stars.

Nothing here is random.
"""
from __future__ import annotations

from typing import List, Optional

from sqlalchemy.orm import Session

from models.game_models import MatchDB, ShowDB, ShowSegmentDB

MAX_KICKOFF = 2
MAX_BOOST = 0.05
FLOOR_RATING = 2.5


class KickoffError(ValueError):
    pass


def is_kickoff(match: Optional[MatchDB]) -> bool:
    return bool(match is not None and (match.notes or {}).get("kickoff"))


def _segments(db: Session, show_id: str) -> List[ShowSegmentDB]:
    return (db.query(ShowSegmentDB).filter(ShowSegmentDB.show_id == show_id)
            .order_by(ShowSegmentDB.position, ShowSegmentDB.id).all())


def kickoff_matches(db: Session, show_id: str) -> List[MatchDB]:
    ids = [s.match_id for s in _segments(db, show_id) if s.segment_type == "match" and s.match_id]
    if not ids:
        return []
    by_id = {m.id: m for m in db.query(MatchDB).filter(MatchDB.id.in_(ids))}
    return [by_id[i] for i in ids if is_kickoff(by_id.get(i))]


def mark(db: Session, show: ShowDB, seg: ShowSegmentDB) -> None:
    """Make a just-booked match part of the kickoff and move it to the front, after any earlier kickoff match."""
    if show.show_type != "ppv":
        raise KickoffError("Only a pay-per-view has a kickoff pre-show.")
    match = db.get(MatchDB, seg.match_id) if seg.match_id else None
    if match is None:
        raise KickoffError("Only a match can go on the kickoff.")
    if len([m for m in kickoff_matches(db, show.id) if m.id != match.id]) >= MAX_KICKOFF:
        raise KickoffError(f"The kickoff holds {MAX_KICKOFF} matches at most.")
    match.notes = {**(match.notes or {}), "kickoff": True}
    db.flush()
    others = [s for s in _segments(db, show.id) if s.id != seg.id]
    ahead = [s for s in others if s.segment_type == "match" and is_kickoff(db.get(MatchDB, s.match_id))]
    rest = [s for s in others if s not in ahead]
    for i, s in enumerate([*ahead, seg, *rest]):
        s.position = i + 1
    db.flush()


def buys_boost(db: Session, show: ShowDB) -> float:
    """Share added to PPV buys by how good the finished kickoff matches were."""
    if show.show_type != "ppv":
        return 0.0
    rated = [m.match_rating for m in kickoff_matches(db, show.id) if m.is_completed and m.match_rating is not None]
    if not rated:
        return 0.0
    avg = sum(rated) / len(rated)
    return round(max(0.0, min(1.0, (avg - FLOOR_RATING) / (5.0 - FLOOR_RATING))) * MAX_BOOST, 4)
