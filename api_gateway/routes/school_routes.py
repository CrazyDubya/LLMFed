import inspect
from sqlalchemy.ext.asyncio import AsyncSession
"""Developmental: a promoter's wrestling school, scouting trips and call-ups."""

from typing import Any, Callable, Dict, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import school_service as school
from game_service import season_service
from game_service.live_show_service import narrative_logger
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-school"])


class ScoutRequest(BaseModel):
    region: str = Field(min_length=1, max_length=20)
    depth: str = Field(min_length=1, max_length=10)


class CoachRequest(BaseModel):
    wrestler_id: Optional[str] = Field(default=None, max_length=64)


async def _mine(db: AsyncSession, user: TokenData, world_id: str) -> Tuple[WorldDB, str]:
    """Only a promoter in this world, for their own promotion. Anyone else gets 404."""
    fed = await season_service.promoter_federation(db, world_id, user.user_id)
    world = await db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    await require_world_write_access(db, user, world_id, fed)
    return world, fed


async def _act(db: AsyncSession, world: WorldDB, fed: str, fn: Callable[[], Any]) -> Dict[str, Any]:
    try:
        res = fn()
        if inspect.isawaitable(res):
            await res
    except ValueError as e:
        await db.rollback()
        text = str(e)
        raise HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)
    await db.commit()
    result = await school.view(db, world, fed)
    await db.rollback()
    return result


@router.get("/worlds/{world_id}/school")
async def api_school(world_id: str, current_user: TokenData = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await school.view(db, world, fed)


@router.post("/worlds/{world_id}/school")
async def api_open_school(world_id: str, current_user: TokenData = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: school.open_school(db, world, fed, narrative_logger(db, world)))


@router.put("/worlds/{world_id}/school/level")
async def api_upgrade_school(world_id: str, current_user: TokenData = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: school.upgrade(db, world, fed))


@router.put("/worlds/{world_id}/school/coach")
async def api_school_coach(world_id: str, body: CoachRequest, current_user: TokenData = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: school.set_coach(db, world, fed, body.wrestler_id))


@router.post("/worlds/{world_id}/school/scouting")
async def api_scout(world_id: str, body: ScoutRequest, current_user: TokenData = Depends(get_current_user),
              db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: school.scout(db, world, fed, body.region, body.depth))


@router.post("/worlds/{world_id}/school/trainees/{trainee_id}/enroll")
async def api_enroll(world_id: str, trainee_id: str, current_user: TokenData = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: school.enroll(db, world, fed, trainee_id, narrative_logger(db, world)))


@router.post("/worlds/{world_id}/school/trainees/{trainee_id}/call-up")
async def api_call_up(world_id: str, trainee_id: str, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: school.call_up(db, world, fed, trainee_id, narrative_logger(db, world)))


@router.delete("/worlds/{world_id}/school/trainees/{trainee_id}")
async def api_release(world_id: str, trainee_id: str, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: school.release(db, world, fed, trainee_id))
