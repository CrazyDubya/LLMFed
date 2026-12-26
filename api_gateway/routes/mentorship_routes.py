"""Mentorship: the promoter pairs veterans with rookies."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import mentorship_service
from game_service.world_service import get_federation
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-mentorship"])


class MentorshipRequest(BaseModel):
    mentor_id: str = Field(min_length=1, max_length=64)
    protege_id: str = Field(min_length=1, max_length=64)


def _fed(db: Session, federation_id: str):
    try:
        return get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


def _today(db: Session, fed) -> str:
    world = db.get(WorldDB, fed.world_id)
    return world.current_game_date if world else ""


@router.get("/federations/{federation_id}/mentorships")
def api_mentorships(federation_id: str, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return mentorship_service.overview(db, fed)


@router.post("/federations/{federation_id}/mentorships")
def api_start_mentorship(federation_id: str, data: MentorshipRequest,
                         current_user: TokenData = Depends(get_current_user),
                         db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        mentorship_service.assign(db, fed, data.mentor_id, data.protege_id, _today(db, fed))
    except mentorship_service.MentorshipError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return mentorship_service.overview(db, fed)


@router.post("/federations/{federation_id}/mentorships/{mentorship_id}/end")
def api_end_mentorship(federation_id: str, mentorship_id: str,
                       current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        mentorship_service.end(db, fed, mentorship_id, _today(db, fed))
    except mentorship_service.MentorshipError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return mentorship_service.overview(db, fed)
