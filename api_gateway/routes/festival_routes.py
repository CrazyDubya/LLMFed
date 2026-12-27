"""Festival week: where it is, who's in town, your shows and your booth."""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import festival_service as festival
from models.game_models import ShowDB

router = APIRouter(prefix="/game/federations/{federation_id}/festival", tags=["game-festival"])


class Booth(BaseModel):
    wrestler_ids: List[str] = Field(min_length=1, max_length=10)


@router.get("")
def api_festival(federation_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return festival.view(db, *own_promotion(db, current_user, federation_id))


@router.post("/booth")
def api_booth(federation_id: str, body: Booth, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        festival.take_booth(db, world, fed, body.wrestler_ids)
    return festival.view(db, world, fed)


@router.post("/shows/{show_id}")
def api_move_show(federation_id: str, show_id: str, current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    show = db.get(ShowDB, show_id)
    if show is None or show.federation_id != fed.id:
        raise HTTPException(status_code=404, detail="Show not found")
    with changing(db):
        festival.move_here(db, world, show)
    return festival.view(db, world, fed)
