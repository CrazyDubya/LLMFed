"""
Rival promoter models: the people who run the AI promotions, what each of
them thinks of every player promoter, their talks, and invasion angles
between promotions.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, Column, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint

from models.db_models import Base
from models.ids import new_id


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class RivalPromoterDB(Base):
    """The person behind an AI promotion: a name, a style and a few words of who they are."""
    __tablename__ = "rival_promoters"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False)
    name = Column(String(60), nullable=False)
    style = Column(String(12), nullable=False)  # shark, old_school, showman, upstart
    catchphrase = Column(String(160), nullable=False)
    respects = Column(String(80), nullable=False)
    despises = Column(String(80), nullable=False)
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (UniqueConstraint("federation_id", name="uq_rival_promoter_federation"),)


class RivalStandingDB(Base):
    """What one rival promoter thinks of one player promotion, and the grudges they hold."""
    __tablename__ = "rival_standings"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    rival_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False)
    player_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False,
                                  index=True)
    regard = Column(Integer, nullable=False, default=0)  # -100..100
    grudges = Column(JSON, nullable=False, default=list)  # [{date, reason, weight}], newest last
    truce_until = Column(String(10), nullable=True)
    last_invasion_date = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)

    __table_args__ = (UniqueConstraint("rival_federation_id", "player_federation_id", name="uq_rival_standing"),)


class RivalTalkDB(Base):
    """A player promoter's word with a rival promoter, and what came of it."""
    __tablename__ = "rival_talks"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    rival_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False)
    player_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False,
                                  index=True)
    game_date = Column(String(10), nullable=False)
    approach = Column(String(20), nullable=False)
    words = Column(Text, nullable=True)
    outcome = Column(String(20), nullable=False)
    regard_change = Column(Integer, nullable=False, default=0)
    reply = Column(Text, nullable=False)
    voiced_by_ai = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime, default=_utc_now)


class RivalCallDB(Base):
    """A rival promoter ringing a player promotion: a complaint, an offer or a dare (game_service.rival_calls)."""
    __tablename__ = "rival_calls"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    rival_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False)
    player_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False,
                                  index=True)
    game_date = Column(String(10), nullable=False)
    answer_by = Column(String(10), nullable=False)
    kind = Column(String(12), nullable=False)  # complaint, offer, dare
    topic = Column(JSON, nullable=False, default=dict)  # the grudge, the wrestler and fee, or the stake
    line = Column(Text, nullable=False)
    status = Column(String(10), nullable=False, default="ringing")  # ringing, running (a dare), answered, missed
    answer = Column(String(12), nullable=True)
    answered_on = Column(String(10), nullable=True)
    outcome = Column(Text, nullable=True)
    regard_change = Column(Integer, nullable=False, default=0, server_default="0")
    closed_on = Column(String(10), nullable=True)
    created_at = Column(DateTime, default=_utc_now)


class InvasionDB(Base):
    """Wrestlers from one promotion turning up on another promotion's show."""
    __tablename__ = "invasions"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    invader_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False,
                                   index=True)
    target_federation_id = Column(String, ForeignKey("game_federations.id", ondelete="CASCADE"), nullable=False,
                                  index=True)
    show_id = Column(String, ForeignKey("shows.id", ondelete="CASCADE"), nullable=False, index=True)
    wrestler_ids = Column(JSON, nullable=False, default=list)
    planned_date = Column(String(10), nullable=False)
    show_date = Column(String(10), nullable=False)
    reason = Column(String(20), nullable=False)  # planned, grudge, challenge
    response = Column(String(20), nullable=True)  # the defending player's answer: brawl, security, ignore
    status = Column(String(12), nullable=False, default="planned")  # planned, done, called_off
    succeeded = Column(Boolean, nullable=True)
    effects = Column(JSON, nullable=True)
    news_id = Column(String, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
