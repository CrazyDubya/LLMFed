"""
Kayfabe press models: dirt sheet writers who keep coming back, the scoops
they file, and the press conference after a promoter's big show.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class ReporterDB(Base):
    """A writer with an outlet, a style, a track record, sources and grudges."""
    __tablename__ = "reporters"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    key = Column(String(20), nullable=False)  # which character from the cast
    name = Column(String(60), nullable=False)
    outlet = Column(String(60), nullable=False)
    style = Column(String(10), nullable=False)  # insider, straight, hater, mark
    accuracy = Column(Float, nullable=False, default=0.7)  # chance a scoop is about something real
    credibility = Column(Integer, nullable=False, default=50)  # 0-100, earned by scoops that come true
    sources = Column(JSON, nullable=False, default=dict)  # {federation_id: 0-100}
    attitude = Column(JSON, nullable=False, default=dict)  # {federation_id: -100..100}
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (UniqueConstraint("world_id", "key", name="uq_reporter_key"),)


class ScoopDB(Base):
    """A rumour a reporter filed about a promotion. Whether it is true stays hidden until it resolves."""
    __tablename__ = "scoops"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    reporter_id = Column(String, ForeignKey("reporters.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)  # unhappy, contract, money, hype
    subject_wrestler_id = Column(String, nullable=True)
    claim = Column(Text, nullable=False)
    is_true = Column(Boolean, nullable=False, default=False)
    game_date = Column(String(10), nullable=False)
    resolves_by = Column(String(10), nullable=False)
    status = Column(String(10), nullable=False, default="pending")  # pending, true, false
    stance = Column(String(10), nullable=True)  # what the promoter said: denied, confirmed, leaked
    news_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class PressConferenceDB(Base):
    """Questions put to a promoter after a big show, and the answers given."""
    __tablename__ = "press_conferences"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    show_id = Column(String, ForeignKey("shows.id", ondelete="CASCADE"), nullable=False, unique=True)
    game_date = Column(String(10), nullable=False)
    expires_date = Column(String(10), nullable=False)
    status = Column(String(10), nullable=False, default="open")  # open, answered, expired
    questions = Column(JSON, nullable=False, default=list)  # [{id, reporter_id, text, choices: [{key, label}]}]
    answers = Column(JSON, nullable=False, default=dict)  # {question_id: choice key}
    effects = Column(JSON, nullable=False, default=list)  # lines saying what each answer did
    created_at = Column(DateTime, default=_utc_now)
