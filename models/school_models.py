"""
Developmental models: a promotion's wrestling school and the prospects it
scouts, trains and calls up.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String, Text

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class SchoolDB(Base):
    """One promotion's wrestling school: its level and its head coach."""
    __tablename__ = "schools"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, unique=True)
    level = Column(Integer, nullable=False, default=1)  # 1 to 3
    coach_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    opened_date = Column(String(10), nullable=False)
    last_scouted_date = Column(String(10), nullable=True)
    graduates = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=_utc_now)


class TraineeDB(Base):
    """A prospect a promotion scouted: still on the indies, in its school, or
    called up. ``potential`` is the true ceiling and stays hidden; the scouting
    report shows a range around it."""
    __tablename__ = "trainees"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, unique=True)
    status = Column(String(12), nullable=False, default="scouted")  # scouted/enrolled/called_up/released/passed
    region = Column(String(30), nullable=False)
    potential = Column(Integer, nullable=False)
    report_low = Column(Integer, nullable=False)
    report_high = Column(Integer, nullable=False)
    weeks = Column(Integer, nullable=False, default=0)
    hurt_weeks = Column(Integer, nullable=False, default=0)
    last_report = Column(Text, nullable=True)
    scouted_date = Column(String(10), nullable=False)
    enrolled_date = Column(String(10), nullable=True)
    finished_date = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
