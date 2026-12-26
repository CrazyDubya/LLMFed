"""What a person follows in a world: wrestlers, promotions and titles."""

from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import can_read_federation, can_read_world
from api_gateway.security import TokenData, get_current_user
from game_service import follow_service, invite_service, subject_follow_service
from models.game_models import GameWrestlerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-follows"])


def _can_see_world(db: Session, user: TokenData, world_id: str) -> bool:
    return can_read_world(db, user, world_id) or invite_service.is_watching(db, world_id, user.user_id)


def _wrestler(db: Session, user: TokenData, wrestler_id: str) -> GameWrestlerDB:
    w = db.get(GameWrestlerDB, wrestler_id)
    if w is None or not _can_see_world(db, user, w.world_id):
        raise HTTPException(status_code=404, detail="Wrestler not found")
    return w


@router.get("/worlds/{world_id}/follows")
def api_follows(world_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The wrestlers, promotions and titles you follow in this world and where each one stands."""
    if db.get(WorldDB, world_id) is None or not _can_see_world(db, current_user, world_id):
        raise HTTPException(status_code=404, detail="World not found")
    data = follow_service.view(db, current_user.user_id, world_id,
                               lambda fid: bool(fid) and can_read_federation(db, current_user, world_id, fid))
    return {**data, "subjects": subject_follow_service.view(db, current_user.user_id, world_id)}


@router.put("/worlds/{world_id}/follows/{subject_kind}/{subject_id}")
def api_follow_subject(world_id: str, subject_kind: Literal["promotion", "title"], subject_id: str,
                       current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Follow a promotion or a title. Following one you already follow changes nothing."""
    world = db.get(WorldDB, world_id)
    if world is None or not _can_see_world(db, current_user, world_id):
        raise HTTPException(status_code=404, detail="World not found")
    try:
        subject_follow_service.follow(db, current_user.user_id, world, subject_kind, subject_id)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return subject_follow_service.view(db, current_user.user_id, world_id)


@router.delete("/worlds/{world_id}/follows/{subject_kind}/{subject_id}")
def api_unfollow_subject(world_id: str, subject_kind: Literal["promotion", "title"], subject_id: str,
                         current_user: TokenData = Depends(get_current_user),
                         db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    if db.get(WorldDB, world_id) is None or not _can_see_world(db, current_user, world_id):
        raise HTTPException(status_code=404, detail="World not found")
    subject_follow_service.unfollow(db, current_user.user_id, world_id, subject_kind, subject_id)
    db.commit()
    return subject_follow_service.view(db, current_user.user_id, world_id)


@router.get("/wrestlers/{wrestler_id}/follow")
def api_follow_state(wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    w = _wrestler(db, current_user, wrestler_id)
    return {"wrestler_id": w.id, "following": follow_service.is_following(db, current_user.user_id, w.id)}


@router.put("/wrestlers/{wrestler_id}/follow")
def api_follow(wrestler_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Follow a wrestler. Following one you already follow changes nothing."""
    w = _wrestler(db, current_user, wrestler_id)
    try:
        follow_service.follow(db, current_user.user_id, w)
    except follow_service.FollowError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return {"wrestler_id": w.id, "following": True}


@router.delete("/wrestlers/{wrestler_id}/follow")
def api_unfollow(wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    w = _wrestler(db, current_user, wrestler_id)
    follow_service.unfollow(db, current_user.user_id, w.id)
    db.commit()
    return {"wrestler_id": w.id, "following": False}
