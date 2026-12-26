"""A franchise that runs itself: its guidance, its queue, and what it decided. The owner's own screen.

Everything here is private to the promotion's owner, like its creative plan.
A rival promoter, a spectator or the world's host gets a refusal.
"""

from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service.franchise import desk_view, guidance as guidance_service, ledger, moves, orders
from game_service.franchise import autopilot
from game_service.world_service import get_federation
from models.franchise_models import FranchiseDecisionDB, FranchiseOrderDB
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-franchise"])


class GuidanceChange(BaseModel):
    mode: Optional[str] = Field(default=None, pattern=r"^(cards|away|on)$")
    guidance: Dict[str, Any] = Field(default_factory=dict)


class NewOrder(BaseModel):
    move: str = Field(min_length=1, max_length=30)
    params: Dict[str, Any] = Field(default_factory=dict)
    when: Optional[Dict[str, Any]] = None
    fallback: str = Field(default="wait", pattern=r"^(wait|next_best|skip|ask)$")
    repeat: str = Field(default="never", pattern=r"^(never|season)$")
    expires_on: Optional[str] = Field(default=None, max_length=10)
    after_order_id: Optional[str] = Field(default=None, max_length=64)


class OrderList(BaseModel):
    order_ids: List[str] = Field(max_length=orders.MAX_ORDERS)


class Answer(BaseModel):
    key: Optional[str] = Field(default=None, max_length=200)  # None leaves it


def _mine(db: Session, user: TokenData, federation_id: str) -> tuple[WorldDB, GameFederationDB]:
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, user, fed.world_id, federation_id)
    return db.get(WorldDB, fed.world_id), fed


def _act(db: Session, world: WorldDB, fed: GameFederationDB, act: Callable[[], Any]) -> Dict[str, Any]:
    try:
        act()
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return desk_view.view(db, world, fed)


@router.get("/federations/{federation_id}/franchise")
def api_franchise(federation_id: str, current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Guidance, queue, waiting decisions and the latest ones made. Its promoter only."""
    world, fed = _mine(db, current_user, federation_id)
    return desk_view.view(db, world, fed)


@router.get("/federations/{federation_id}/franchise/decisions")
def api_decisions(federation_id: str, limit: int = Query(default=50, ge=1, le=200),
                  before_tick: Optional[int] = Query(default=None, ge=0), min_weight: int = Query(default=1, ge=1, le=5),
                  current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The record of what the franchise decided, newest first, a page at a time."""
    _world, fed = _mine(db, current_user, federation_id)
    rows = ledger.recent(db, fed.id, limit=limit, min_weight=min_weight,
                         until_tick=before_tick - 1 if before_tick is not None else None)
    return {"decisions": [ledger.serialize(r) for r in rows]}


@router.put("/federations/{federation_id}/franchise/guidance")
def api_set_guidance(federation_id: str, data: GuidanceChange, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, federation_id)
    return _act(db, world, fed, lambda: guidance_service.save(db, fed, mode=data.mode, changes=data.guidance))


@router.post("/federations/{federation_id}/franchise/orders")
def api_add_order(federation_id: str, data: NewOrder, current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, federation_id)
    return _act(db, world, fed, lambda: orders.add(
        db, world, fed, move=data.move, params=data.params, when=data.when, fallback=data.fallback,
        repeat=data.repeat, expires_on=data.expires_on, after_order_id=data.after_order_id))


@router.put("/federations/{federation_id}/franchise/orders")
def api_reorder(federation_id: str, data: OrderList, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Put the queue in a new order. The list holds every waiting move."""
    world, fed = _mine(db, current_user, federation_id)
    return _act(db, world, fed, lambda: orders.reorder(db, fed.id, data.order_ids))


@router.delete("/federations/{federation_id}/franchise/orders/{order_id}")
def api_cancel_order(federation_id: str, order_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, federation_id)
    order = db.get(FranchiseOrderDB, order_id)
    if order is None or order.federation_id != fed.id:
        raise HTTPException(status_code=404, detail="That move isn't in your queue.")
    return _act(db, world, fed, lambda: orders.cancel(db, order, world.current_game_date))


@router.post("/federations/{federation_id}/franchise/decisions/{decision_id}/answer")
def api_answer(federation_id: str, decision_id: str, data: Answer, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Settle a decision the franchise kept for its owner."""
    world, fed = _mine(db, current_user, federation_id)
    row = db.get(FranchiseDecisionDB, decision_id)
    if row is None or row.federation_id != fed.id:
        raise HTTPException(status_code=404, detail="Decision not found")
    return _act(db, world, fed, lambda: autopilot.answer(moves.desk(db, world, fed), row, data.key))
