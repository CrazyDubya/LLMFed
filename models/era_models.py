"""
Long runs: hundreds to a million seasons played in broad strokes from where a world stands (game_service.eras).
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, ForeignKey, Index, Integer, String

from models.db_models import Base
from models.ids import new_id

__all__ = ["EraRunDB", "EraPageDB", "EraMomentDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class EraRunDB(Base):
    """One long run. It starts from a copy, so the world it came from is never changed.

    ``from_world_id`` isn't called ``world_id`` on purpose: save points copy every table that has one, and a run
    can be many times bigger than its world.
    """
    __tablename__ = "era_runs"

    id = Column(String, primary_key=True, default=_uuid)
    from_world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(100), nullable=False)
    created_by = Column(String, nullable=False)  # a users.id
    seats = Column(JSON, nullable=False, default=dict)  # {house id in the run: users.id}
    began = Column(Integer, nullable=False)
    year = Column(Integer, nullable=False)  # the next season to play
    until = Column(Integer, nullable=False)  # the first season not asked for
    status = Column(String(10), nullable=False, default="ready")  # ready, running, stopped, stuck, failed
    note = Column(String(300), nullable=True)  # why it isn't running, for everyone
    stop_on = Column(JSON, nullable=False, default=list)
    loose = Column(JSON, nullable=False, default=list)  # seasons of a generation not yet bound into a page
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class EraPageDB(Base):
    """A page of a run's history: a season, a generation, an era, or a law that had to be undone."""
    __tablename__ = "era_pages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    run_id = Column(String, ForeignKey("era_runs.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(10), nullable=False)  # season, generation, era, undo, mended
    year = Column(Integer, nullable=False)
    to_year = Column(Integer, nullable=False)
    data = Column(JSON, nullable=False)

    __table_args__ = (Index("ix_era_pages_run_kind_year", "run_id", "kind", "year"),)


class EraMomentDB(Base):
    """The whole world at one point of a run, to carry on from or come back to."""
    __tablename__ = "era_moments"

    id = Column(String, primary_key=True, default=_uuid)
    run_id = Column(String, ForeignKey("era_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    year = Column(Integer, nullable=False)
    label = Column(String(200), nullable=False)
    is_now = Column(Integer, nullable=False, default=0)  # 1 for the one the run carries on from
    state = Column(JSON, nullable=False)
    created_at = Column(DateTime, default=_utc_now)
