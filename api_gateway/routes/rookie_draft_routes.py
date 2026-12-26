"""The league's yearly rookie draft: the class, the order and your list."""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import rookie_draft_service

router = APIRouter(prefix="/game", tags=["game-rookie-draft"])


class Board(BaseModel):
    wrestler_ids: List[str] = Field(max_length=250)


@router.get("/federations/{federation_id}/rookie-draft")
def api_rookie_draft(federation_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """This year's class in your order, who picks when, and how the last draft went."""
    world, _fed = own_promotion(db, current_user, federation_id)
    return rookie_draft_service.view(db, world, federation_id)


@router.put("/federations/{federation_id}/rookie-draft")
def api_rank_rookies(federation_id: str, body: Board, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Set your order for the class."""
    world, _fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        rookie_draft_service.rank(db, world, federation_id, body.wrestler_ids)
    return rookie_draft_service.view(db, world, federation_id)
