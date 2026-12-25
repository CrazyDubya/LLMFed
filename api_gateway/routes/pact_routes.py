"""What two promotions agree on for a while, like a bet with something real on it."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import pact_service
from game_service.live_show_service import narrative_logger
from models.game_models import GameFederationDB, PromotionPactDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-pacts"])


class PactOffer(BaseModel):
    pact_kind: Literal["bet", "no_poach", "dare"]
    partner_federation_id: str = Field(min_length=1, max_length=64)
    stake: Optional[Literal["star", "dark"]] = None
    price: Optional[int] = Field(default=None, ge=pact_service.MIN_PRICE, le=pact_service.MAX_PRICE,
                                 description="What breaking a no-poach pact costs")
    measure: Optional[Literal["rating", "fans", "classics", "money"]] = Field(default=None, description="For a dare")
    goal: Optional[float] = Field(default=None, gt=0, le=1e8, allow_inf_nan=False, description="For a dare")
    mine: Optional[str] = Field(default=None, max_length=64, description="Your wrestler on the line, for a star bet")
    theirs: Optional[str] = Field(default=None, max_length=64, description="Their wrestler on the line, for a star bet")


class PactAnswer(BaseModel):
    yes: bool


def _world(db: Session, user: TokenData, federation_id: str) -> WorldDB:
    """Only the promoter who runs it: the page shows what they've agreed in private."""
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_world_write_access(db, user, fed.world_id, fed.id)
    return db.get(WorldDB, fed.world_id)


def _pact(db: Session, federation_id: str, pact_id: str) -> PromotionPactDB:
    pact = db.get(PromotionPactDB, pact_id)
    if pact is None or federation_id not in (pact.proposer_federation_id, pact.partner_federation_id):
        raise HTTPException(status_code=404, detail="Offer not found")
    return pact


def _refuse(db: Session, e: ValueError) -> HTTPException:
    db.rollback()
    return HTTPException(status_code=409, detail=str(e))


@router.get("/federations/{federation_id}/pacts")
def api_pacts(federation_id: str, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _world(db, current_user, federation_id)
    return pact_service.view(db, world, federation_id)


@router.post("/federations/{federation_id}/pacts", status_code=201)
def api_offer_pact(federation_id: str, body: PactOffer, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Offer one to another promotion. An AI promoter answers at once."""
    world = _world(db, current_user, federation_id)
    try:
        pact_service.propose(db, world, federation_id, body.partner_federation_id, body.pact_kind,
                             body.model_dump(exclude={"pact_kind", "partner_federation_id"}), narrative_logger(db, world))
    except ValueError as e:
        raise _refuse(db, e) from e
    db.commit()
    return pact_service.view(db, world, federation_id)


@router.put("/federations/{federation_id}/pacts/{pact_id}")
def api_answer_pact(federation_id: str, pact_id: str, body: PactAnswer,
                    current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Say yes or no to another promoter's offer."""
    world = _world(db, current_user, federation_id)
    try:
        pact_service.answer(db, world, _pact(db, federation_id, pact_id), federation_id, body.yes,
                            narrative_logger(db, world))
    except ValueError as e:
        raise _refuse(db, e) from e
    db.commit()
    return pact_service.view(db, world, federation_id)


@router.delete("/federations/{federation_id}/pacts/{pact_id}")
def api_withdraw_pact(federation_id: str, pact_id: str, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Take back an offer nobody has answered."""
    world = _world(db, current_user, federation_id)
    try:
        pact_service.withdraw(db, _pact(db, federation_id, pact_id), federation_id)
    except ValueError as e:
        raise _refuse(db, e) from e
    db.commit()
    return pact_service.view(db, world, federation_id)
