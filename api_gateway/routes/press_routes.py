import inspect
from sqlalchemy.ext.asyncio import AsyncSession
"""Kayfabe press: the writers covering a promoter, their scoops, press conferences and leaks."""

from typing import Any, Callable, Dict, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import press_service as press
from game_service import season_service
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-press"])


class AnswersRequest(BaseModel):
    answers: Dict[str, str] = Field(default_factory=dict, max_length=10)


class LeakRequest(BaseModel):
    reporter_id: str = Field(min_length=1, max_length=64)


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
        await press.ensure_reporters(db, world)
        res = fn()
        if inspect.isawaitable(res):
            await res
    except ValueError as e:
        await db.rollback()
        text = str(e)
        raise HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)
    await db.commit()
    result = await press.view(db, world, fed)
    await db.rollback()
    return result


@router.get("/worlds/{world_id}/press")
async def api_press(world_id: str, current_user: TokenData = Depends(get_current_user),
              db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    if await press.ensure_reporters(db, world):
        await db.commit()
    return await press.view(db, world, fed)


@router.post("/worlds/{world_id}/press/conferences/{conference_id}/answers")
async def api_answer_press(world_id: str, conference_id: str, body: AnswersRequest,
                     current_user: TokenData = Depends(get_current_user),
                     db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: press.answer(db, world, fed, conference_id, body.answers))


@router.post("/worlds/{world_id}/press/leaks")
async def api_leak(world_id: str, body: LeakRequest, current_user: TokenData = Depends(get_current_user),
             db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: press.leak(db, world, fed, body.reporter_id))
