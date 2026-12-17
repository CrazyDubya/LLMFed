"""
Wrestler intents: what a wrestler wants from the booker, and the booker's answer.

An intent starts ``pending``. A booker (NPC rules or the player promoter)
grants or denies it; a pending one expires after ``INTENT_EXPIRY_DAYS``.
A granted match intent becomes ``fulfilled`` once it is booked.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, JSON, String, Text

from models.db_models import Base
from models.ids import new_id

__all__ = ["WrestlerIntentDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class WrestlerIntentDB(Base):
    """A wrestler's request to the booker (match, challenge, title shot, feud, alliance)."""
    __tablename__ = "wrestler_intents"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=False, index=True)
    # match_request, challenge, title_shot, feud_proposal, alliance_proposal,
    # raise_request, release_request, time_off, gimmick_change, booking_complaint
    intent_type = Column(String(30), nullable=False)
    target_wrestler_id = Column(String, ForeignKey("game_wrestlers.id"), nullable=True)
    championship_id = Column(String, ForeignKey("championships.id"), nullable=True)
    payload = Column(JSON, default=dict)
    source = Column(String(10), nullable=False, default="agent")  # agent or player
    # pending, granted, denied, expired, fulfilled
    status = Column(String(12), nullable=False, default="pending", index=True)
    created_date = Column(String(10), nullable=False)
    resolved_date = Column(String(10), nullable=True)
    resolution_note = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
