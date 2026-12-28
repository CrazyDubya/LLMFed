"""Seasons: the year's calendar, award voting, challenges and the trophy case."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.route_guards import require_readable_world_dep
from api_gateway.routes._common import rollback_value_error
from api_gateway.security import TokenData, get_current_user
from game_service import season_service as season
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-season"])


class VoteRequest(BaseModel):
    nominee_id: str = Field(min_length=1, max_length=64)


class ChallengeRequest(BaseModel):
    key: str = Field(min_length=1, max_length=30)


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
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    fed = season.promoter_federation(db, world_id, current_user.user_id)
    result = season.view(db, world, current_user.user_id, fed, year)
    db.rollback()  # progress shown fresh is not saved on a read
    return result


@router.put("/worlds/{world_id}/season/awards/{award_id}/vote")
def api_vote(
    world_id: str,
    award_id: str,
    body: VoteRequest,
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    try:
        season.vote(db, world, current_user.user_id, award_id, body.nominee_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    db.commit()
    fed = season.promoter_federation(db, world_id, current_user.user_id)
    result = season.view(db, world, current_user.user_id, fed)
    db.rollback()
    return result


@router.post("/worlds/{world_id}/season/challenges")
def api_pick_challenge(
    world_id: str,
    body: ChallengeRequest,
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    fed = _own_federation(db, current_user, world_id)
    try:
        season.pick_challenge(db, world, fed, body.key)
    except ValueError as e:
        raise rollback_value_error(db, e)
    db.commit()
    result = season.view(db, world, current_user.user_id, fed)
    db.rollback()
    return result


@router.delete("/worlds/{world_id}/season/challenges/{challenge_id}", status_code=204)
def api_drop_challenge(
    world_id: str,
    challenge_id: str,
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Response:
    fed = _own_federation(db, current_user, world_id)
    try:
        season.drop_challenge(db, world, fed, challenge_id)
    except ValueError as e:
        raise rollback_value_error(db, e)
    db.commit()
    return Response(status_code=204)
