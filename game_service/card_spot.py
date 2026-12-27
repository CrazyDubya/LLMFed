"""Where a match sits on its show: its segment, the show, and whether it is the main event.

A match being simulated asks this from half a dozen places. The show hands the
answer over once (``place``), the way it hands over the ring and the crowd's
favourites; a match simulated on its own looks it up.
"""

from typing import Optional

from sqlalchemy.orm import Session

from models.game_models import MatchDB, ShowDB, ShowSegmentDB


def place(match: MatchDB, segment: ShowSegmentDB) -> None:
    """The show is about to run this match in this segment."""
    match._segment = segment
    match._main_event = None


def segment_of(db: Session, match: MatchDB) -> Optional[ShowSegmentDB]:
    segment = getattr(match, "_segment", None)
    if segment is None:
        segment = db.query(ShowSegmentDB).filter(ShowSegmentDB.match_id == match.id).first()
    return segment


def show_of(db: Session, match: MatchDB) -> Optional[ShowDB]:
    segment = segment_of(db, match)
    return db.get(ShowDB, segment.show_id) if segment is not None else None


def is_main_event(db: Session, match: MatchDB, segment: ShowSegmentDB) -> bool:
    """Whether this is the last match on the card."""
    known = getattr(match, "_main_event", None)
    if known is not None:
        return known
    last = db.query(ShowSegmentDB.position).filter(
        ShowSegmentDB.show_id == segment.show_id, ShowSegmentDB.segment_type == "match",
    ).order_by(ShowSegmentDB.position.desc()).first()
    main = last is not None and last[0] == segment.position
    if getattr(match, "_segment", None) is segment:
        match._main_event = main
    return main
