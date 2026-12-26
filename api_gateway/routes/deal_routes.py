"""Deals between promotions: loans, trades and joint supershows, each needing both sides' yes."""

from typing import Any, Callable, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway import websocket_hub
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import ai_deal_service, promoter_deal_service as deals
from game_service.world_service import get_federation
from models.game_models import GameFederationDB, GameNarrativeLogDB, PlayerDB, PromoterDealDB, WorldDB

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


def _logger(db: Session, world: WorldDB) -> Callable:
    def log_event(event_type: str, description: str, involved: list = None, importance: int = 5):
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
            event_type=event_type, description=description, involved_entities=involved or [],
            importance=importance,
        ))
    return log_event


def _federation_world(db: Session, user: TokenData, federation_id: str) -> WorldDB:
    try:
        federation = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, user, federation.world_id, federation_id)
    return db.get(WorldDB, federation.world_id)


def _deal(db: Session, deal_id: str) -> PromoterDealDB:
    deal = db.get(PromoterDealDB, deal_id)
    if deal is None:
        raise HTTPException(status_code=404, detail="Deal not found")
    return deal


def _side(db: Session, user: TokenData, deal: PromoterDealDB) -> str:
    """Which promotion in the deal the user runs; anyone else is turned away."""
    for federation_id in (deal.partner_federation_id, deal.proposer_federation_id):
        if db.query(PlayerDB).filter_by(
            user_id=user.user_id, world_id=deal.world_id, federation_id=federation_id,
            player_type="promoter", is_active=True,
        ).first():
            return federation_id
    raise HTTPException(status_code=403, detail="Only the two promoters in this deal can see or answer it.")


def _done(db: Session, deal: PromoterDealDB, viewer: str) -> Dict[str, Any]:
    db.commit()
    db.refresh(deal)
    return deals.serialize(db, deal, viewer)


@router.get("/federations/{federation_id}/deals")
def api_deals(federation_id: str, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """A promoter's deals, who they can deal with, and the wrestlers either side could put in."""
    world = _federation_world(db, current_user, federation_id)
    return deals.overview(db, world, federation_id)


@router.post("/federations/{federation_id}/deals", status_code=201)
def api_propose(federation_id: str, data: DealProposal, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Offer a loan, a trade or a joint supershow to another promoter. Nothing happens until they accept."""
    world = _federation_world(db, current_user, federation_id)
    try:
        if data.kind == "loan":
            if data.loan is None:
                raise HTTPException(status_code=400, detail="A loan needs a wrestler and a length.")
            deal = deals.propose_loan(db, world, federation_id, data.partner_federation_id,
                                      data.loan.wrestler_id, data.loan.weeks, data.loan.fee)
        elif data.kind == "supershow":
            if data.supershow is None:
                raise HTTPException(status_code=400, detail="A supershow needs one of your upcoming shows.")
            deal = deals.propose_supershow(db, world, federation_id, data.partner_federation_id,
                                           data.supershow.show_id, data.supershow.guest_share,
                                           data.supershow.segments_each)
        else:
            if data.trade is None:
                raise HTTPException(status_code=400, detail="A trade needs wrestlers.")
            deal = deals.propose_trade(db, world, federation_id, data.partner_federation_id,
                                       data.trade.give_wrestler_ids, data.trade.get_wrestler_ids, data.trade.cash)
        # An AI promotion answers on the spot. What comes back is what now stands:
        # the deal done, turned down, or their counter-offer waiting on the player.
        deal = ai_deal_service.answer(db, world, deal, _logger(db, world))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    return _done(db, deal, federation_id)


@router.post("/deals/{deal_id}/accept")
def api_accept(deal_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The other promoter's yes. The deal happens straight away."""
    deal = _deal(db, deal_id)
    side = _side(db, current_user, deal)
    if side != deal.partner_federation_id:
        raise HTTPException(status_code=403, detail="Only the promoter this deal was offered to can accept it.")
    world = db.get(WorldDB, deal.world_id)
    try:
        deals.accept(db, deal, world, _logger(db, world))
        proposer = db.get(GameFederationDB, deal.proposer_federation_id)
        if ai_deal_service.is_ai(proposer):
            ai_deal_service.warm(db, world, proposer, db.get(GameFederationDB, side))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    return _done(db, deal, side)


class HostDecision(BaseModel):
    approve: bool


def _host_decide_sync(db: Session, deal_id: str, approve: bool, current_user: TokenData) -> tuple[str, Dict[str, Any]]:
    from game_service import invite_service, league_rules

    deal = _deal(db, deal_id)
    world = db.get(WorldDB, deal.world_id)
    if current_user.role != "admin" and not invite_service.is_host(world, current_user.user_id):
        raise HTTPException(status_code=404, detail="Deal not found")
    try:
        deals.host_decide(db, deal, world, approve, _logger(db, world))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    payload = {
        "id": deal.id,
        "status": deal.status,
        "outcome": deal.outcome,
        "awaiting_host": league_rules.view(db, world, None, True)["awaiting_host"],
    }
    return deal.world_id, payload


@router.post("/deals/{deal_id}/host")
async def api_host_decide(deal_id: str, data: HostDecision, current_user: TokenData = Depends(get_current_user),
                          db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The host lets a trade or loan through, or vetoes it (league rules with the host veto on)."""
    world_id, payload = await run_in_threadpool(_host_decide_sync, db, deal_id, data.approve, current_user)
    await websocket_hub.publish_league_delta(world_id, "deal_host_decided", {
        "deal_id": payload["id"],
        "status": payload["status"],
        "outcome": payload["outcome"],
    })
    return payload


@router.post("/deals/{deal_id}/decline")
def api_decline(deal_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    deal = _deal(db, deal_id)
    side = _side(db, current_user, deal)
    if side != deal.partner_federation_id:
        raise HTTPException(status_code=403, detail="Only the promoter this deal was offered to can decline it.")
    try:
        deals.decline(db, deal, db.get(WorldDB, deal.world_id).current_game_date)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return _done(db, deal, side)


@router.post("/deals/{deal_id}/withdraw")
def api_withdraw(deal_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    deal = _deal(db, deal_id)
    side = _side(db, current_user, deal)
    if side != deal.proposer_federation_id:
        raise HTTPException(status_code=403, detail="Only the promoter who made this offer can withdraw it.")
    try:
        deals.withdraw(db, deal, db.get(WorldDB, deal.world_id).current_game_date)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return _done(db, deal, side)
