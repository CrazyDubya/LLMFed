"""
Deals between promoters in the same world: loans, trades and joint supershows.

One promoter proposes, the other accepts or declines. A deal starts
``proposed`` and ends ``declined``, ``withdrawn``, ``expired`` (no answer in
time) or ``void`` (it could no longer go through). An accepted trade is
``completed`` at once; an accepted loan is ``active`` until the wrestler goes
home, then ``completed``. An accepted supershow is ``active`` until its show
has run and the gate is split, then ``completed``.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, ForeignKey, String, Text

from models.db_models import Base
from models.ids import new_id

__all__ = ["PromoterDealDB", "PromotionPactDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class PromoterDealDB(Base):
    """A deal one promoter offers another."""
    __tablename__ = "promoter_deals"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)  # loan, trade, supershow
    status = Column(String(20), nullable=False, default="proposed")
    proposer_federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    partner_federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    # loan: wrestler_id, lender_federation_id, weeks, fee, salary_weekly, and once
    # accepted original_contract_id and loan_contract_id.
    # trade: give_wrestler_ids, get_wrestler_ids, cash (proposer pays partner when positive).
    # supershow: host_federation_id, guest_federation_id, guest_share (percent of the gate),
    # segments_each, and once settled gate and guest_cut.
    terms = Column(JSON, nullable=False, default=dict)
    show_id = Column(String, nullable=True, index=True)  # a supershow's show, on the host's schedule
    proposed_on = Column(String(10), nullable=False)
    respond_by = Column(String(10), nullable=False)
    decided_on = Column(String(10), nullable=True)
    starts_on = Column(String(10), nullable=True)
    ends_on = Column(String(10), nullable=True)
    outcome = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)


class PromotionPactDB(Base):
    """Something two promotions agree on for a while, rather than swap: a bet, a no-poach pact or a dare.

    It starts ``proposed`` and ends ``declined``, ``withdrawn`` or ``expired``, or
    runs as ``active`` until it is ``settled``, ``broken`` or ``void`` (it couldn't be settled).
    """
    __tablename__ = "promotion_pacts"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(12), nullable=False)  # bet, no_poach, dare
    status = Column(String(12), nullable=False, default="proposed", index=True)
    proposer_federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    partner_federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    terms = Column(JSON, nullable=False, default=dict)
    result = Column(JSON(none_as_null=True), nullable=True)
    proposed_on = Column(String(10), nullable=False)
    respond_by = Column(String(10), nullable=False)
    starts_on = Column(String(10), nullable=True)
    ends_on = Column(String(10), nullable=True)
    outcome = Column(Text, nullable=True)  # in words, for both sides
    created_at = Column(DateTime, default=_utc_now)
