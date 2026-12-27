"""Keep long-running worlds light: old detail goes, the story stays.

Most of a world's size is the spot-by-spot record of every match, and every
checkpoint copies it again. Once a week, on Mondays:

- the ``match_events`` rows of shows older than ``EVENT_DAYS`` go. They are a
  second copy of the match's own log, read only while a show is live;
- matches on shows older than a year keep their highlights and lose the rest,
  unless the match was a classic (``CLASSIC_RATING`` stars or more). Results,
  ratings, finishes, commentary and history are untouched;
- ordinary social posts older than a year go; viral ones stay.

Work is done oldest first, a few hundred shows a week, so a world that was
already old when this arrived catches up over some weeks. A cursor per kind in
``world_state`` remembers how far it got. Nothing here is random.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional, Tuple

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, undefer

from game_service import lookups
from models.core_models import WorldDB, WorldStateDB
from models.show_models import MatchDB, MatchEventDB, ShowDB, ShowSegmentDB
from models.wrestler_models import SocialMediaPostDB

STATE_KEY = "archive"
EVENT_DAYS = 30
DETAIL_DAYS = 365
POST_DAYS = 365
CLASSIC_RATING = 4.5
HIGHLIGHT_TIER = 2
SHOWS_PER_WEEK = 300


def _before(day: str, days: int) -> str:
    return (date.fromisoformat(day) - timedelta(days=days)).isoformat()


def _cursor_row(db: Session, world_id: str) -> WorldStateDB:
    row = lookups.one(db, WorldStateDB, world_id=world_id, key=STATE_KEY)
    if row is None:
        row = WorldStateDB(world_id=world_id, key=STATE_KEY, value={})
        db.add(row)
    return row


def _next_shows(db: Session, world_id: str, after: Optional[List[str]], cutoff: str) -> List[Tuple[str, str]]:
    """The next (date, show id) pairs past the cursor and at or before the cutoff."""
    query = db.query(ShowDB.game_date, ShowDB.id).filter(
        ShowDB.world_id == world_id, ShowDB.is_completed.is_(True), ShowDB.game_date <= cutoff)
    if after:
        day, show_id = after
        query = query.filter((ShowDB.game_date > day) | ((ShowDB.game_date == day) & (ShowDB.id > show_id)))
    return [tuple(r) for r in query.order_by(ShowDB.game_date, ShowDB.id).limit(SHOWS_PER_WEEK)]


def _match_ids(show_ids: List[str]):
    return select(ShowSegmentDB.match_id).where(
        ShowSegmentDB.show_id.in_(show_ids), ShowSegmentDB.match_id.isnot(None))


def trim(match: MatchDB) -> bool:
    """Drop a match's ordinary spots. True if there was anything to drop."""
    log = match.simulation_log or []
    if (match.match_rating or 0) >= CLASSIC_RATING or (match.notes or {}).get("highlights_only"):
        return False
    called = {line.get("spot_index") for line in ((match.commentary or {}).get("lines") or [])}
    kept = [
        # The booth's lines point at a spot's place in the full log, so keep it.
        {**spot, "index": i} if match.commentary else dict(spot)
        for i, spot in enumerate(log) if (spot.get("highlight_tier") or 1) >= HIGHLIGHT_TIER or i in called
    ]
    if len(kept) == len(log):
        return False
    match.simulation_log = kept
    match.notes = {**(match.notes or {}), "highlights_only": True}
    return True


def weekly(db: Session, world: WorldDB, game_date: str) -> Dict[str, int]:
    """One week's tidying. Returns how much went, for the log and tests."""
    row = _cursor_row(db, world.id)
    cursor = dict(row.value or {})
    done = {"events": 0, "matches": 0, "posts": 0}

    shows = _next_shows(db, world.id, cursor.get("events"), _before(game_date, EVENT_DAYS))
    if shows:
        done["events"] = db.execute(delete(MatchEventDB).where(
            MatchEventDB.match_id.in_(_match_ids([sid for _, sid in shows]))
        ).execution_options(synchronize_session=False)).rowcount or 0
        cursor["events"] = list(shows[-1])

    shows = _next_shows(db, world.id, cursor.get("matches"), _before(game_date, DETAIL_DAYS))
    if shows:
        for match in db.query(MatchDB).options(undefer(MatchDB.simulation_log)).filter(
            MatchDB.id.in_(_match_ids([sid for _, sid in shows])), MatchDB.is_completed.is_(True),
        ):
            done["matches"] += trim(match)
        cursor["matches"] = list(shows[-1])

    done["posts"] = db.execute(delete(SocialMediaPostDB).where(
        SocialMediaPostDB.world_id == world.id, SocialMediaPostDB.game_date <= _before(game_date, POST_DAYS),
        SocialMediaPostDB.is_viral.isnot(True),
    ).execution_options(synchronize_session=False)).rowcount or 0

    if cursor != (row.value or {}):
        row.value = cursor
    db.flush()
    return done
