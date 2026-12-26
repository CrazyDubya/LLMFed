"""Connect a world to a group chat. Only its host can, and nobody is shown the address again."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import chat_channel_service as chat
from models.game_models import WorldDB

router = APIRouter(prefix="/game/worlds/{world_id}/chat-channel", tags=["game-chat-channel"])


class Channel(BaseModel):
    """Leave the address out to change only what is posted."""
    url: Optional[str] = Field(default=None, max_length=300)
    kinds: List[str] = Field(max_length=5)


def _world(db: Session, user: TokenData, world_id: str, host: bool = False) -> WorldDB:
    require_world_read_access(db, user, world_id)
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    if host:
        try:
            chat._require_host(world, user.user_id)
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e)) from e
    return world


@router.get("")
def api_channel(world_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return chat.view(db, _world(db, current_user, world_id), current_user.user_id)


@router.put("")
def api_connect(world_id: str, body: Channel, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _world(db, current_user, world_id, host=True)
    with changing(db):
        chat.connect(db, world, current_user.user_id, body.url, body.kinds)
    return chat.view(db, world, current_user.user_id)


@router.delete("")
def api_disconnect(world_id: str, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _world(db, current_user, world_id, host=True)
    with changing(db):
        chat.disconnect(db, world, current_user.user_id)
    return chat.view(db, world, current_user.user_id)


@router.post("/test")
def api_test(world_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world = _world(db, current_user, world_id, host=True)
    with changing(db):
        sent = chat.try_it(db, world, current_user.user_id)
    return {**chat.view(db, world, current_user.user_id), "sent": sent}
