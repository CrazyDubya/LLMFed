"""The touring champion: see game_service.touring_title_service."""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import touring_title_service as tour

router = APIRouter(prefix="/game/federations/{federation_id}/touring-title", tags=["game-touring-title"])


class NewTour(BaseModel):
    name: str = Field(min_length=3, max_length=60)
    division: Literal["men", "women", "open"] = "open"
    invite: List[str] = Field(max_length=20)


class Challenger(BaseModel):
    wrestler_id: Optional[str] = None


@router.get("")
def api_tour(federation_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return tour.view(db, *own_promotion(db, current_user, federation_id))


@router.post("")
def api_start(federation_id: str, body: NewTour, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        said = tour.start(db, world, fed, body.name, body.division, body.invite)
    return {**tour.view(db, world, fed), "said": said}


@router.post("/join")
def api_join(federation_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        tour.join(db, world, fed)
    return tour.view(db, world, fed)


@router.post("/leave")
def api_leave(federation_id: str, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        tour.leave(db, world, fed)
    return tour.view(db, world, fed)


@router.put("/challenger")
def api_challenger(federation_id: str, body: Challenger, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        tour.choose(db, world, fed, body.wrestler_id)
    return tour.view(db, world, fed)
