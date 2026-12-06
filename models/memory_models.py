"""
Character memory: what a wrestler remembers of a month or a year.

Raw detail (matches, title reigns, the narrative log) stays where it is. On
the 1st of each month every wrestler with anything to remember gets one
``tier=1`` row for the month just ended; on January 1 they get one
``tier=2`` row for the year. Prompts read these short summaries instead of
the raw rows, so a long career fits in a small prompt.

``federation_id`` is set (and ``wrestler_id`` left empty) for a
federation's own year in review.
"""

from datetime import datetime, timezone

from sqlalchemy import (
    Column, DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint,
)

from models.db_models import Base
from models.ids import new_id

__all__ = ["WrestlerMemoryDB", "MEMORY_TIER_MONTH", "MEMORY_TIER_YEAR"]

MEMORY_TIER_MONTH = 1
MEMORY_TIER_YEAR = 2


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class WrestlerMemoryDB(Base):
    """One compacted memory: a month (tier 1) or a year (tier 2)."""
    __tablename__ = "wrestler_memories"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=True, index=True)
    tier = Column(Integer, nullable=False)
    period_start = Column(String(10), nullable=False)
    period_end = Column(String(10), nullable=False)
    summary = Column(Text, nullable=False)
    # record, opponents, titles_won, titles_lost, best_match, notable, goals
    salient = Column(JSON, default=dict)
    source = Column(String(10), nullable=False, default="template")  # template or llm
    created_date = Column(String(10), nullable=False)
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (
        UniqueConstraint("wrestler_id", "tier", "period_start", name="uq_wrestler_memory_period"),
    )
