"""Deals between player promoters: loans, trades and joint supershows, each needing both promoters' yes."""

from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import promoter_deal_service as deals
from game_service.world_service import get_federation
from models.game_models import GameNarrativeLogDB, PlayerDB, PromoterDealDB, WorldDB
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/game", tags=["game-deals"])


class LoanTerms(BaseModel):
    wrestler_id: str
    weeks: int = Field(ge=deals.MIN_LOAN_WEEKS, le=deals.MAX_LOAN_WEEKS)
    fee: float = Field(default=0, ge=0, le=deals.MAX_MONEY)


class TradeTerms(BaseModel):
    give_wrestler_ids: List[str] = Field(default_factory=list, max_length=deals.MAX_TRADE_EACH)
    get_wrestler_ids: List[str] = Field(default_factory=list, max_length=deals.MAX_TRADE_EACH)
    cash: float = Field(default=0, ge=-deals.MAX_MONEY, le=deals.MAX_MONEY)


class SupershowTerms(BaseModel):
    show_id: str
    guest_share: int = Field(default=50, ge=deals.MIN_GUEST_SHARE, le=deals.MAX_GUEST_SHARE)
    segments_each: int = Field(default=deals.DEFAULT_SEGMENTS_EACH, ge=deals.MIN_SEGMENTS_EACH,
                               le=deals.MAX_SEGMENTS_EACH)


class DealProposal(BaseModel):
    kind: Literal["loan", "trade", "supershow"]
    partner_federation_id: str
    loan: Optional[LoanTerms] = None
    trade: Optional[TradeTerms] = None
    supershow: Optional[SupershowTerms] = None


def _logger(db: AsyncSession, world: WorldDB) -> Callable:
    def log_event(event_type: str, description: str, involved: list = None, importance: int = 5):
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
            event_type=event_type, description=description, involved_entities=involved or [],
            importance=importance,
        ))
    return log_event


async def _federation_world(db: AsyncSession, user: TokenData, federation_id: str) -> WorldDB:
    try:
        federation = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, user, federation.world_id, federation_id)
    return await db.get(WorldDB, federation.world_id)


async def _deal(db: AsyncSession, deal_id: str) -> PromoterDealDB:
    deal = await db.get(PromoterDealDB, deal_id)
    if deal is None:
        raise HTTPException(status_code=404, detail="Deal not found")
    return deal


async def _side(db: AsyncSession, user: TokenData, deal: PromoterDealDB) -> str:
    """Which promotion in the deal the user runs; anyone else is turned away."""
    for federation_id in (deal.partner_federation_id, deal.proposer_federation_id):
        if (await db.scalars(select(PlayerDB).filter_by(user_id=user.user_id, world_id=deal.world_id, federation_id=federation_id, player_type="promoter", is_active=True))).first():
            return federation_id
    raise HTTPException(status_code=403, detail="Only the two promoters in this deal can see or answer it.")


async def _done(db: AsyncSession, deal: PromoterDealDB, viewer: str) -> Dict[str, Any]:
    await db.commit()
    await db.refresh(deal)
    return await deals.serialize(db, deal, viewer)


@router.get("/federations/{federation_id}/deals")
async def api_deals(federation_id: str, current_user: TokenData = Depends(get_current_user),
              db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """A promoter's deals, who they can deal with, and the wrestlers either side could put in."""
    world = await _federation_world(db, current_user, federation_id)
    return await deals.overview(db, world, federation_id)


@router.post("/federations/{federation_id}/deals", status_code=201)
async def api_propose(federation_id: str, data: DealProposal, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Offer a loan, a trade or a joint supershow to another promoter. Nothing happens until they accept."""
    world = await _federation_world(db, current_user, federation_id)
    try:
        if data.kind == "loan":
            if data.loan is None:
                raise HTTPException(status_code=400, detail="A loan needs a wrestler and a length.")
            deal = await deals.propose_loan(db, world, federation_id, data.partner_federation_id,
                                      data.loan.wrestler_id, data.loan.weeks, data.loan.fee)
        elif data.kind == "supershow":
            if data.supershow is None:
                raise HTTPException(status_code=400, detail="A supershow needs one of your upcoming shows.")
            deal = await deals.propose_supershow(db, world, federation_id, data.partner_federation_id,
                                           data.supershow.show_id, data.supershow.guest_share,
                                           data.supershow.segments_each)
        else:
            if data.trade is None:
                raise HTTPException(status_code=400, detail="A trade needs wrestlers.")
            deal = await deals.propose_trade(db, world, federation_id, data.partner_federation_id,
                                       data.trade.give_wrestler_ids, data.trade.get_wrestler_ids, data.trade.cash)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return await _done(db, deal, federation_id)


@router.post("/deals/{deal_id}/accept")
async def api_accept(deal_id: str, current_user: TokenData = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The other promoter's yes. The deal happens straight away."""
    deal = await _deal(db, deal_id)
    side = await _side(db, current_user, deal)
    if side != deal.partner_federation_id:
        raise HTTPException(status_code=403, detail="Only the promoter this deal was offered to can accept it.")
    world = await db.get(WorldDB, deal.world_id)
    try:
        await deals.accept(db, deal, world, _logger(db, world))
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    return await _done(db, deal, side)


class HostDecision(BaseModel):
    approve: bool


@router.post("/deals/{deal_id}/host")
async def api_host_decide(deal_id: str, data: HostDecision, current_user: TokenData = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The host lets a trade or loan through, or vetoes it (league rules with the host veto on)."""
    from game_service import invite_service, league_rules

    deal = await _deal(db, deal_id)
    world = await db.get(WorldDB, deal.world_id)
    if current_user.role != "admin" and not invite_service.is_host(world, current_user.user_id):
        raise HTTPException(status_code=404, detail="Deal not found")
    try:
        await deals.host_decide(db, deal, world, data.approve, _logger(db, world))
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    return {"id": deal.id, "status": deal.status, "outcome": deal.outcome,
            "awaiting_host": (await league_rules.view(db, world, None, True))["awaiting_host"]}


@router.post("/deals/{deal_id}/decline")
async def api_decline(deal_id: str, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    deal = await _deal(db, deal_id)
    side = await _side(db, current_user, deal)
    if side != deal.partner_federation_id:
        raise HTTPException(status_code=403, detail="Only the promoter this deal was offered to can decline it.")
    try:
        deals.decline(db, deal, (await db.get(WorldDB, deal.world_id)).current_game_date)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return await _done(db, deal, side)


@router.post("/deals/{deal_id}/withdraw")
async def api_withdraw(deal_id: str, current_user: TokenData = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    deal = await _deal(db, deal_id)
    side = await _side(db, current_user, deal)
    if side != deal.proposer_federation_id:
        raise HTTPException(status_code=403, detail="Only the promoter who made this offer can withdraw it.")
    try:
        deals.withdraw(db, deal, (await db.get(WorldDB, deal.world_id)).current_game_date)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return await _done(db, deal, side)
