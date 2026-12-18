from sqlalchemy.ext.asyncio import AsyncSession
"""Seasons: the year's calendar, award voting, challenges and the trophy case."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from agent_service.database import get_db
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


async def _world(db: AsyncSession, user: TokenData, world_id: str) -> WorldDB:
    """Players and watchers see the season and vote. Anyone else gets 404."""
    world = await db.get(WorldDB, world_id)
    if world is None or not (await can_read_world(db, user, world_id)
                             or await invite_service.is_watching(db, world_id, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


async def _fail(db: AsyncSession, e: ValueError) -> HTTPException:
    await db.rollback()
    text = str(e)
    return HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)


async def _own_federation(db: AsyncSession, user: TokenData, world_id: str) -> str:
    fed = await season.promoter_federation(db, world_id, user.user_id)
    if not fed:
        raise HTTPException(status_code=403, detail="Only a promoter in this world can take on challenges")
    await require_world_write_access(db, user, world_id, fed)
    return fed


@router.get("/worlds/{world_id}/season")
async def api_season(
    world_id: str,
    year: Optional[int] = Query(default=None, ge=1, le=9999),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    world = await _world(db, current_user, world_id)
    fed = await season.promoter_federation(db, world_id, current_user.user_id)
    result = await season.view(db, world, current_user.user_id, fed, year)
    await db.rollback()  # progress shown fresh is not saved on a read
    return result


@router.put("/worlds/{world_id}/season/awards/{award_id}/vote")
async def api_vote(
    world_id: str,
    award_id: str,
    body: VoteRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    world = await _world(db, current_user, world_id)
    try:
        await season.vote(db, world, current_user.user_id, award_id, body.nominee_id)
    except ValueError as e:
        raise await _fail(db, e)
    await db.commit()
    fed = await season.promoter_federation(db, world_id, current_user.user_id)
    result = await season.view(db, world, current_user.user_id, fed)
    await db.rollback()
    return result


@router.post("/worlds/{world_id}/season/challenges")
async def api_pick_challenge(
    world_id: str,
    body: ChallengeRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    world = await _world(db, current_user, world_id)
    fed = await _own_federation(db, current_user, world_id)
    try:
        await season.pick_challenge(db, world, fed, body.key)
    except ValueError as e:
        raise await _fail(db, e)
    await db.commit()
    result = await season.view(db, world, current_user.user_id, fed)
    await db.rollback()
    return result


@router.delete("/worlds/{world_id}/season/challenges/{challenge_id}", status_code=204)
async def api_drop_challenge(
    world_id: str,
    challenge_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    world = await _world(db, current_user, world_id)
    fed = await _own_federation(db, current_user, world_id)
    try:
        await season.drop_challenge(db, world, fed, challenge_id)
    except ValueError as e:
        raise await _fail(db, e)
    await db.commit()
    return Response(status_code=204)
