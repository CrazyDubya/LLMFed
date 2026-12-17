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

from sqlalchemy import Boolean, Column, DateTime, Float, ForeignKey, Integer, String, Text

from models.db_models import Base
from models.ids import new_id

__all__ = ["BackstageIncidentDB", "BackstageTalkDB", "BookerTalkDB"]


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


class BookerTalkDB(Base):
    """A wrestler player's word with their booker: an ask, in their own words, and the booker's answer.

    The ask becomes a Locker Room request (``intent_id``). An AI booker answers at once; a player
    promoter answers in the Locker Room, and their note is the reply. ``reply`` holds an AI booker's
    words; a player promoter's answer is read from the request.
    """
    __tablename__ = "booker_talks"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    talk_date = Column(String(10), nullable=False)
    ask = Column(String(20), nullable=False)  # match, challenge, title_shot, feud, alliance
    target_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    championship_id = Column(String, ForeignKey("championships.id"), nullable=True)
    words = Column(Text, nullable=True)  # what the wrestler said
    pitch_score = Column(Integer, nullable=True)  # 0-5, from the rules judge
    intent_id = Column(String, ForeignKey("wrestler_intents.id"), nullable=True)
    reply = Column(Text, nullable=True)  # an AI booker's answer
    voiced_by_ai = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=_utc_now)


class BackstageIncidentDB(Base):
    """Something that went wrong backstage, waiting on the promoter (game_service.incident_service).

    ``status`` is ``open`` until the promoter handles it (``handled``), a week goes by
    with nothing done (``ignored``), or someone involved leaves (``void``).
    """
    __tablename__ = "backstage_incidents"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)  # fight, no_show, prank, refusal
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)  # at fault
    other_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)  # the other one, if any
    occurred_on = Column(String(10), nullable=False)
    summary = Column(Text, nullable=False)
    status = Column(String(10), nullable=False, default="open")
    response = Column(String(20), nullable=True)  # fine, suspend, talk, storyline
    handled_on = Column(String(10), nullable=True)
    fine_amount = Column(Float, nullable=True)
    suspended_until = Column(String(10), nullable=True)
    storyline_id = Column(String, ForeignKey("storylines.id"), nullable=True)
    outcome = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
