"""
Deals between promoters in the same world: loans, trades and joint supershows.

One promoter proposes, the other accepts or declines. A deal starts
``proposed`` and ends ``declined``, ``withdrawn``, ``expired`` (no answer in
time) or ``void`` (it could no longer go through). An accepted trade is
``completed`` at once; an accepted loan is ``active`` until the wrestler goes
home, then ``completed``.
"""

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime, ForeignKey, String, Text

from models.db_models import Base
from models.ids import new_id

__all__ = ["PromoterDealDB"]


def _utc_now():
    return datetime.now(timezone.utc)


def _uuid():
    return new_id()


class PromoterDealDB(Base):
    """A deal one promoter offers another."""
    __tablename__ = "promoter_deals"

    id = Column(String, primary_key=True, default=_uuid)
    world_id = Column(String, ForeignKey("worlds.id", ondelete="CASCADE"), nullable=False, index=True)
    kind = Column(String(20), nullable=False)  # loan, trade
    status = Column(String(20), nullable=False, default="proposed")
    proposer_federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    partner_federation_id = Column(String, ForeignKey("game_federations.id"), nullable=False, index=True)
    # loan: wrestler_id, lender_federation_id, weeks, fee, salary_weekly, and once
    # accepted original_contract_id and loan_contract_id.
    # trade: give_wrestler_ids, get_wrestler_ids, cash (proposer pays partner when positive).
    terms = Column(JSON, nullable=False, default=dict)
    proposed_on = Column(String(10), nullable=False)
    respond_by = Column(String(10), nullable=False)
    decided_on = Column(String(10), nullable=True)
    starts_on = Column(String(10), nullable=True)
    ends_on = Column(String(10), nullable=True)
    outcome = Column(Text, nullable=True)
    created_at = Column(DateTime, default=_utc_now)
    updated_at = Column(DateTime, default=_utc_now, onupdate=_utc_now)
