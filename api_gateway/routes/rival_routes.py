import inspect
from sqlalchemy.ext.asyncio import AsyncSession
"""Rival promoters: the people behind the AI promotions, talks with them, and invasions."""

from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy
from game_service import rival_service as rivals
from game_service import season_service
from game_service.snapshot_service import get_world_lock
from game_service.world_service import lock_world_for_tick
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-rivals"])


class TalkRequest(BaseModel):
    approach: str = Field(min_length=1, max_length=20)
    words: Optional[str] = Field(default=None, max_length=3000)


class InvasionRequest(BaseModel):
    show_id: str = Field(min_length=1, max_length=64)
    wrestler_ids: List[str] = Field(default_factory=list, max_length=10)


class ResponseRequest(BaseModel):
    response: str = Field(min_length=1, max_length=20)


async def _mine(db: AsyncSession, user: TokenData, world_id: str) -> Tuple[WorldDB, str]:
    """Only a promoter in this world, for their own promotion. Anyone else gets 404."""
    fed = await season_service.promoter_federation(db, world_id, user.user_id)
    world = await db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    await require_world_write_access(db, user, world_id, fed)
    return world, fed


async def _act(db: AsyncSession, world: WorldDB, fed: str, fn: Callable[[], Any]) -> Dict[str, Any]:
    async with get_world_lock(world.id):
        try:
            # Share the tick's database lock, including across server workers.
            world = await lock_world_for_tick(db, world.id)
            if world is None:
                raise ValueError("World not found")
            async with llm_policy.world_scope(db, world):
                await rivals.ensure_rivals(db, world)
                res = fn()
                if inspect.isawaitable(res):
                    await res
        except ValueError as e:
            await db.rollback()
            text = str(e)
            raise HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)
        await db.commit()
        result = await rivals.view(db, world, fed)
        await db.rollback()
        return result


@router.get("/worlds/{world_id}/rivals")
async def api_rivals(world_id: str, current_user: TokenData = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    if await rivals.ensure_rivals(db, world):
        await db.commit()
    return await rivals.view(db, world, fed)


@router.post("/worlds/{world_id}/rivals/{rival_id}/talks")
async def api_rival_talk(world_id: str, rival_id: str, body: TalkRequest,
                   current_user: TokenData = Depends(get_current_user),
                   db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: rivals.talk(db, world, fed, rival_id, body.approach, body.words))


@router.post("/worlds/{world_id}/rivals/invasions")
async def api_plan_invasion(world_id: str, body: InvasionRequest, current_user: TokenData = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: rivals.plan_invasion(db, world, fed, body.show_id, body.wrestler_ids))


@router.post("/worlds/{world_id}/rivals/invasions/{invasion_id}/call-off")
async def api_call_off_invasion(world_id: str, invasion_id: str, current_user: TokenData = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: rivals.call_off(db, world, fed, invasion_id))


@router.post("/worlds/{world_id}/rivals/invasions/{invasion_id}/response")
async def api_answer_invasion(world_id: str, invasion_id: str, body: ResponseRequest,
                        current_user: TokenData = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    return await _act(db, world, fed, lambda: rivals.respond(db, world, fed, invasion_id, body.response))
