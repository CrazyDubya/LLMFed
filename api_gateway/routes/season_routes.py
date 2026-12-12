"""Seasons: the year's calendar, award voting, challenges and the trophy case."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import can_read_world, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service
from game_service import season_service as season
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-season"])


class VoteRequest(BaseModel):
    nominee_id: str = Field(min_length=1, max_length=64)


class ChallengeRequest(BaseModel):
    key: str = Field(min_length=1, max_length=30)


def _world(db: Session, user: TokenData, world_id: str) -> WorldDB:
    """Players and watchers see the season and vote. Anyone else gets 404."""
    world = db.get(WorldDB, world_id)
    if world is None or not (can_read_world(db, user, world_id)
                             or invite_service.is_watching(db, world_id, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


def _fail(db: Session, e: ValueError) -> HTTPException:
    db.rollback()
    text = str(e)
    return HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)


def _own_federation(db: Session, user: TokenData, world_id: str) -> str:
    fed = season.promoter_federation(db, world_id, user.user_id)
    if not fed:
        raise HTTPException(status_code=403, detail="Only a promoter in this world can take on challenges")
    require_world_write_access(db, user, world_id, fed)
    return fed


@router.get("/worlds/{world_id}/season")
def api_season(
    world_id: str,
    year: Optional[int] = Query(default=None, ge=1, le=9999),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _world(db, current_user, world_id)
    fed = season.promoter_federation(db, world_id, current_user.user_id)
    result = season.view(db, world, current_user.user_id, fed, year)
    db.rollback()  # progress shown fresh is not saved on a read
    return result


@router.put("/worlds/{world_id}/season/awards/{award_id}/vote")
def api_vote(
    world_id: str,
    award_id: str,
    body: VoteRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _world(db, current_user, world_id)
    try:
        season.vote(db, world, current_user.user_id, award_id, body.nominee_id)
    except ValueError as e:
        raise _fail(db, e)
    db.commit()
    fed = season.promoter_federation(db, world_id, current_user.user_id)
    result = season.view(db, world, current_user.user_id, fed)
    db.rollback()
    return result


@router.post("/worlds/{world_id}/season/challenges")
def api_pick_challenge(
    world_id: str,
    body: ChallengeRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _world(db, current_user, world_id)
    fed = _own_federation(db, current_user, world_id)
    try:
        season.pick_challenge(db, world, fed, body.key)
    except ValueError as e:
        raise _fail(db, e)
    db.commit()
    result = season.view(db, world, current_user.user_id, fed)
    db.rollback()
    return result


@router.delete("/worlds/{world_id}/season/challenges/{challenge_id}", status_code=204)
def api_drop_challenge(
    world_id: str,
    challenge_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Response:
    world = _world(db, current_user, world_id)
    fed = _own_federation(db, current_user, world_id)
    try:
        season.drop_challenge(db, world, fed, challenge_id)
    except ValueError as e:
        raise _fail(db, e)
    db.commit()
    return Response(status_code=204)
