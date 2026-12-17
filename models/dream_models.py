"""
Dream matches: an exhibition between wrestlers pulled from any of a person's
worlds or checkpoints. Nothing about one touches canon: no match on any card,
no record, no popularity, no relationship. A dream match belongs to the person
who ran it, like an inbox, so checkpoints and branches don't copy it.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, Float, ForeignKey, Integer, String, Text

from models.db_models import Base
from models.ids import new_id

__all__ = ["DreamMatchDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class DreamMatchDB(Base):
    """One exhibition and how it went."""
    __tablename__ = "dream_matches"

    id = Column(String, primary_key=True, default=_uuid)
    # The world it was run from (where it is listed), and who ran it.
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    game_date = Column(String(10), nullable=True)  # that world's date when it ran
    match_type = Column(String(30), nullable=False, default="singles")
    # [{key, name, label, source, world_id, snapshot_id, wrestler_id, as_of, team}]
    entrants = Column(JSON, nullable=False, default=list)
    winner_keys = Column(JSON, nullable=False, default=list)
    finish_type = Column(String(30), nullable=True)
    finish_description = Column(Text, nullable=True)
    match_rating = Column(Float, nullable=True)
    duration_minutes = Column(Integer, nullable=True)
    spots = Column(JSON, nullable=False, default=list)
    bout_order = Column(JSON, nullable=True)  # entries and eliminations, for big matches
    created_at = Column(DateTime, default=_utc_now)
