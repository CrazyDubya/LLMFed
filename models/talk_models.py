"""
Backstage talks: a promoter pulls a wrestler aside for a word.

The promoter picks an approach from a fixed menu. The outcome (morale, a
promise, a grievance heard, contract talks opened early) comes from rules
over the wrestler's state, never from the reply's text. The reply is only
the wrestler's voice: the LLM when the world allows it, a line from a
template otherwise.

A promise stays ``open`` until it is ``kept`` (the match happened by the
deadline), ``broken`` (the deadline passed), or ``void`` (the wrestler left).
"""

from datetime import datetime, timezone

from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, String, Text

from models.db_models import Base
from models.ids import new_id

__all__ = ["BackstageTalkDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class BackstageTalkDB(Base):
    """One backstage talk between a federation's promoter and a wrestler."""
    __tablename__ = "backstage_talks"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    talk_date = Column(String(10), nullable=False)
    # praise, listen, promise_match, promise_title_shot, discuss_contract
    approach = Column(String(30), nullable=False)
    words = Column(Text, nullable=True)  # what the promoter said, if anything
    reply = Column(Text, nullable=False)  # the wrestler's answer, in character
    voiced_by_ai = Column(Boolean, nullable=False, default=False)
    # pleased, unmoved, grievance, content, promised, doubtful, contract_talks
    outcome = Column(String(30), nullable=False)
    grievance = Column(String(30), nullable=True)  # pay, bookings, losing, none
    morale_change = Column(Integer, nullable=False, default=0)
    promise_kind = Column(String(20), nullable=True)  # match, title_shot
    championship_id = Column(String, ForeignKey("championships.id"), nullable=True)
    promise_deadline = Column(String(10), nullable=True)
    promise_status = Column(String(10), nullable=True)  # open, kept, broken, void
    promise_closed_date = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)
