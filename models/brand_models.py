"""
Brand models: a promotion split into two or three weekly shows, each with
its own roster, and the yearly draft that reshuffles them.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, UniqueConstraint

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class BrandDB(Base):
    """One brand of a promotion: its name, its weekly show and the day it airs."""
    __tablename__ = "brands"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    name = Column(String(40), nullable=False)
    show_name = Column(String(60), nullable=False)
    show_day = Column(Integer, nullable=False)  # 0 Monday .. 6 Sunday
    position = Column(Integer, nullable=False, default=0)
    split_date = Column(String(10), nullable=False)  # game date the split was announced
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (UniqueConstraint("federation_id", "name", name="uq_brand_name"),)


class BrandRosterDB(Base):
    """Which brand a wrestler works for. A signed wrestler with no row here is unassigned."""
    __tablename__ = "brand_rosters"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    brand_id = Column(String, ForeignKey("brands.id", ondelete="CASCADE"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False)
    how = Column(String(20), nullable=False, default="assigned")  # split, draft, trade, assigned
    is_protected = Column(Boolean, nullable=False, default=False)
    assigned_date = Column(String(10), nullable=False)

    __table_args__ = (UniqueConstraint("federation_id", "wrestler_id", name="uq_brand_roster_wrestler"),)


class BrandDraftDB(Base):
    """One year's draft: open during draft week, done once the picks are in."""
    __tablename__ = "brand_drafts"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    year = Column(Integer, nullable=False)
    status = Column(String(10), nullable=False, default="open")  # open, done
    opened_date = Column(String(10), nullable=False)
    draft_date = Column(String(10), nullable=False)
    picks = Column(JSON, nullable=False, default=list)  # [{round, pick, brand_id, wrestler_id}]
    trades = Column(JSON, nullable=False, default=list)  # [{date, wrestler_ids, brand_ids}]

    __table_args__ = (UniqueConstraint("federation_id", "year", name="uq_brand_draft_year"),)
