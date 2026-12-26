"""The writers' room: hire writers, take or bin what they pitch."""

from typing import Any, Dict

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import writers_room_service as room

router = APIRouter(prefix="/game/federations/{federation_id}/writers", tags=["game-writers"])


class Rest(BaseModel):
    resting: bool


class Decision(BaseModel):
    take: bool


@router.get("")
def api_room(federation_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return room.view(db, *own_promotion(db, current_user, federation_id))


@router.post("/{writer_id}")
def api_hire(federation_id: str, writer_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        room.hire(db, world, fed, writer_id)
    return room.view(db, world, fed)


@router.delete("/{writer_id}")
def api_let_go(federation_id: str, writer_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        room.let_go(db, world, fed, writer_id)
    return room.view(db, world, fed)


@router.put("/{writer_id}/rest")
def api_rest(federation_id: str, writer_id: str, body: Rest, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        room.rest(db, world, fed, writer_id, body.resting)
    return room.view(db, world, fed)


@router.post("/pitches/{pitch_id}")
def api_decide(federation_id: str, pitch_id: str, body: Decision, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        room.decide(db, world, fed, pitch_id, body.take)
    return room.view(db, world, fed)
