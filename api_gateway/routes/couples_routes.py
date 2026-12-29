"""On-screen couples: pair two wrestlers, answer a rival, and end it."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import couples_service as couples
from game_service.live_show_service import narrative_logger

router = APIRouter(prefix="/game/federations/{federation_id}/couples", tags=["game-couples"])


class Pair(BaseModel):
    a: str = Field(max_length=64)
    b: str = Field(max_length=64)


class Rival(BaseModel):
    write_in: bool


class Split(BaseModel):
    """With ``turns``, the wrestler in the address turns on the other one."""
    turns: bool = False


@router.get("")
def api_couples(federation_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return couples.view(db, *own_promotion(db, current_user, federation_id))


@router.post("")
def api_pair(federation_id: str, body: Pair, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        couples.pair(db, world, fed, body.a, body.b, narrative_logger(db, world))
    return couples.view(db, world, fed)


@router.post("/{wrestler_id}/rival")
def api_rival(federation_id: str, wrestler_id: str, body: Rival, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        couples.answer_rival(db, world, fed, wrestler_id, body.write_in)
    return couples.view(db, world, fed)


@router.post("/{wrestler_id}/split")
def api_split(federation_id: str, wrestler_id: str, body: Split, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        couples.split(db, world, fed, wrestler_id, body.turns, narrative_logger(db, world))
    return couples.view(db, world, fed)
