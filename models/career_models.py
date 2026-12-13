"""
Career mode models: a wrestler player's career profile (agent, working hurt,
side money, farewell tour) and the log of career moves they make.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, Text

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class CareerProfileDB(Base):
    """One wrestler's career choices that last: their agent, an injury they're
    working through, money from side gigs, and a farewell tour if one is on."""
    __tablename__ = "career_profiles"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, unique=True)
    agent = Column(String(10), nullable=False, default="none")  # none, steady, shark
    agent_hired_date = Column(String(10), nullable=True)
    side_earnings = Column(Integer, nullable=False, default=0)
    hurt_until = Column(String(10), nullable=True)  # working hurt until this date
    hurt_matches = Column(Integer, nullable=False, default=0)
    farewell_announced_date = Column(String(10), nullable=True)
    farewell_shows_left = Column(Integer, nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class CareerMoveDB(Base):
    """One career move and what came of it.

    ``kind`` is pitch, agent, work_hurt, sit_out, aggravated, gig, post, farewell
    or retired. A pitch to a promoter run by a player stays ``pending`` until
    they decide; everything else is ``done`` at once.
    """
    __tablename__ = "career_moves"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=True, index=True)
    kind = Column(String(20), nullable=False)
    status = Column(String(15), nullable=False, default="done")  # pending, approved, turned_down, done
    detail = Column(JSON, nullable=False, default=dict)
    outcome = Column(Text, nullable=True)
    move_date = Column(String(10), nullable=False)
    decided_date = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
