"""Benefit shows: give a night's gate to a hurt wrestler or a cause."""

from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import benefit_service
from models.game_models import ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-benefits"])


class Benefit(BaseModel):
    """Who it's for: a hurt wrestler, or a cause."""
    wrestler_id: Optional[str] = Field(default=None, max_length=64)
    cause: Optional[str] = Field(default=None, max_length=30)


def _own_show(db: Session, user: TokenData, show_id: str) -> Tuple[WorldDB, ShowDB]:
    show = db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    world, _fed = own_promotion(db, user, show.federation_id)
    return world, show


@router.get("/shows/{show_id}/benefit")
def api_benefit(show_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Whether your show is a benefit, and who it could be for."""
    world, show = _own_show(db, current_user, show_id)
    return benefit_service.view(db, world, show)


@router.put("/shows/{show_id}/benefit")
def api_plan_benefit(show_id: str, body: Benefit, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Make your show a benefit."""
    world, show = _own_show(db, current_user, show_id)
    with changing(db):
        if (body.wrestler_id is None) == (body.cause is None):
            raise ValueError("Pick a wrestler or a cause.")
        benefit_service.plan(db, show, wrestler_id=body.wrestler_id, cause=body.cause)
    return benefit_service.view(db, world, show)


@router.delete("/shows/{show_id}/benefit")
def api_drop_benefit(show_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Make it an ordinary show again."""
    world, show = _own_show(db, current_user, show_id)
    with changing(db):
        benefit_service.plan(db, show)
    return benefit_service.view(db, world, show)
