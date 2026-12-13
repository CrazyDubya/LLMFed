"""
Season models: year-end awards with their votes, and seasonal challenges that
earn a promotion a trophy.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class SeasonAwardDB(Base):
    """One award for one year: its nominees, and once announced, its winner and tally.

    Nominees are named on Dec 1 and voting runs until the awards are announced
    on Dec 31. ``nominees`` holds ``{"id", "label", "detail"}`` for each one;
    ``tally`` holds ``{nominee_id: {"writers", "fans", "people", "total"}}``.
    """
    __tablename__ = "season_awards"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    year = Column(Integer, nullable=False)
    category = Column(String(30), nullable=False)
    status = Column(String(20), nullable=False, default="nominated")  # nominated, awarded
    nominees = Column(JSON, nullable=False, default=list)
    winner_id = Column(String, nullable=True)
    winner_label = Column(String(200), nullable=True)
    tally = Column(JSON(none_as_null=True), nullable=True)
    nominated_date = Column(String(10), nullable=True)
    awarded_date = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    __table_args__ = (UniqueConstraint("world_id", "year", "category", name="uq_season_awards_year_category"),)


class SeasonAwardVoteDB(Base):
    """A player's or watcher's vote for one nominee. One per person per award."""
    __tablename__ = "season_award_votes"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    award_id = Column(String, ForeignKey("season_awards.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(String, ForeignKey("users.id"), nullable=False, index=True)
    nominee_id = Column(String, nullable=False)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    __table_args__ = (UniqueConstraint("award_id", "user_id", name="uq_season_award_votes_award_user"),)


class SeasonChallengeDB(Base):
    """A goal a promotion took on for the year. Met, it's a trophy; unmet on Dec 31, it's missed.

    Progress counts only what happens after the challenge was picked;
    ``baseline`` holds what was true then (the budget, say).
    """
    __tablename__ = "season_challenges"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    year = Column(Integer, nullable=False)
    key = Column(String(30), nullable=False)
    status = Column(String(20), nullable=False, default="active")  # active, completed, missed
    progress = Column(Integer, nullable=False, default=0)
    target = Column(Integer, nullable=False, default=1)
    baseline = Column(JSON, nullable=False, default=dict)
    picked_date = Column(String(10), nullable=False)
    completed_date = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)

    __table_args__ = (
        UniqueConstraint("world_id", "federation_id", "year", "key", name="uq_season_challenges_fed_year_key"),
    )
