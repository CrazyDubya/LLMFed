"""
A franchise that can run itself: its guidance, its queue of planned moves, and the record of what it decided.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String, Text

from models.db_models import Base
from models.ids import new_id

__all__ = ["FranchiseGuidanceDB", "FranchiseOrderDB", "FranchiseDecisionDB", "SeasonSkipDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class FranchiseGuidanceDB(Base):
    """How one promotion wants to be run when nobody is at the desk (game_service.franchise.guidance)."""
    __tablename__ = "franchise_guidance"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, unique=True)
    # cards: only fill empty cards and answer requests when away. away: run everything while away.
    # on: run everything, always.
    mode = Column(String(10), nullable=False, default="cards")
    guidance = Column(JSON, nullable=False, default=dict)
    # What the autopilot remembers between days: this year's plan, planned title changes, cover dates.
    memory = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class FranchiseOrderDB(Base):
    """One planned move in a promotion's queue (game_service.franchise.orders)."""
    __tablename__ = "franchise_orders"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    position = Column(Integer, nullable=False, default=0)
    move = Column(String(30), nullable=False)
    params = Column(JSON, nullable=False, default=dict)
    due_when = Column(JSON, nullable=False, default=dict)  # {"type": "now" | "date" | ...}
    after_order_id = Column(String, nullable=True)  # waits until this one is done
    fallback = Column(String(10), nullable=False, default="wait")  # wait, next_best, skip, ask
    repeat = Column(String(10), nullable=False, default="never")  # never, season
    expires_on = Column(String(10), nullable=True)
    status = Column(String(10), nullable=False, default="queued")  # queued, done, skipped, expired, canceled
    tries = Column(Integer, nullable=False, default=0)
    last_note = Column(Text, nullable=True)
    created_on = Column(String(10), nullable=False)
    finished_on = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class FranchiseDecisionDB(Base):
    """One decision made for a promotion: what was weighed, what was picked, why, and what came of it."""
    __tablename__ = "franchise_decisions"
    __table_args__ = (Index("ix_franchise_decisions_fed_tick", "federation_id", "tick"),)

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False)
    tick = Column(Integer, nullable=False)
    seq = Column(Integer, nullable=False, default=0)  # the order they were made in, within the day
    game_date = Column(String(10), nullable=False)
    kind = Column(String(30), nullable=False)
    source = Column(String(10), nullable=False, default="guidance")  # guidance, queue, owner
    status = Column(String(10), nullable=False, default="done")  # done, waiting, left, failed
    headline = Column(Text, nullable=False)
    reason = Column(Text, nullable=True)
    options = Column(JSON, nullable=False, default=list)
    weight = Column(Integer, nullable=False, default=1)  # 1 routine to 5 season-shaping
    subject_id = Column(String, nullable=True)  # the wrestler it was about, if any
    before = Column(JSON(none_as_null=True), nullable=True)
    outcome = Column(Text, nullable=True)
    outcome_on = Column(String(10), nullable=True)
    answer_by = Column(String(10), nullable=True)  # when a waiting decision settles itself
    created_at = Column(DateTime, default=_utc_now)


class SeasonSkipDB(Base):
    """A stretch of seasons the franchises play by themselves while their owners are away (game_service.franchise.skips)."""
    __tablename__ = "season_skips"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    proposed_by = Column(String, nullable=False)  # player id
    seasons = Column(Integer, nullable=False)
    from_date = Column(String(10), nullable=False)
    until_date = Column(String(10), nullable=False)
    status = Column(String(10), nullable=False, default="proposed")  # proposed, running, done, stopped, failed, canceled
    # {player_id: {"stop_on": [...]}} for everyone who has agreed. What stops it for one owner is theirs alone.
    agreed = Column(JSON, nullable=False, default=dict)
    # {federation_id: {"budget", "prestige", ...}}: where each franchise stood when it started.
    started_with = Column(JSON, nullable=False, default=dict)
    # Written as each season ends: {"year", "public": {...}, "private": {federation_id: {...}}}
    chapters = Column(JSON, nullable=False, default=list)
    stop_reason = Column(String(200), nullable=True)  # for everyone
    stop_details = Column(JSON, nullable=False, default=dict)  # {federation_id: "why"}, for that owner alone
    snapshot_id = Column(String, nullable=True)
    days_total = Column(Integer, nullable=False)
    days_done = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=_utc_now)
    finished_at = Column(DateTime, nullable=True)
