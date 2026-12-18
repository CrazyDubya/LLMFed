"""Live show night: run a show segment by segment, call audibles, and follow along."""

import inspect
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import can_read_world, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service, llm_policy
from game_service import live_show_service as live
from game_service.snapshot_service import get_world_lock
from game_service.world_service import lock_world_for_tick
from models.core_models import PlayerDB
from models.game_models import ShowDB, WorldDB
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/game", tags=["game-live-show"])


class AudibleRequest(BaseModel):
    kind: str = Field(pattern=r"^(cut_short|run_in|change_finish)$")
    wrestler_id: Optional[str] = Field(default=None, max_length=64)
    for_wrestler_id: Optional[str] = Field(default=None, max_length=64)


class ReactRequest(BaseModel):
    segment_id: str = Field(min_length=1, max_length=64)
    reaction: str = Field(pattern=r"^(cheer|boo|fire|sleep)$")


async def _world(db: AsyncSession, user: TokenData, world_id: str) -> WorldDB:
    """Players and watchers follow live shows. Anyone else gets 404, as if the world weren't there."""
    world = await db.get(WorldDB, world_id)
    if world is None or not (await can_read_world(db, user, world_id)
                             or await invite_service.is_watching(db, world_id, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


async def _promoter_federation(db: AsyncSession, user: TokenData, world_id: str) -> Optional[str]:
    row = (await db.execute(select(PlayerDB.federation_id).where(PlayerDB.user_id == user.user_id, PlayerDB.world_id == world_id, PlayerDB.player_type == "promoter"))).first()
    return row[0] if row else None


async def _show(db: AsyncSession, world_id: str, show_id: str) -> ShowDB:
    show = (await db.scalars(select(ShowDB).where(ShowDB.id == show_id, ShowDB.world_id == world_id))).first()
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


async def _fail(db: AsyncSession, e: ValueError) -> HTTPException:
    await db.rollback()
    text = str(e)
    return HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)


@router.get("/worlds/{world_id}/live")
async def api_tonight(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, List[Dict[str, Any]]]:
    """Shows running live now, and your own shows that can go live tonight."""
    world = await _world(db, current_user, world_id)
    return {"shows": await live.tonight(db, world, await _promoter_federation(db, current_user, world_id))}


@router.get("/worlds/{world_id}/live/{show_id}")
async def api_live_view(
    world_id: str,
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The night so far. A show that hasn't gone live is visible only to the promoter who books it."""
    await _world(db, current_user, world_id)
    show = await _show(db, world_id, show_id)
    yours = await _promoter_federation(db, current_user, world_id) == show.federation_id
    if not show.live_state and not yours and current_user.role != "admin":
        raise HTTPException(status_code=404, detail="Show not found")
    result = await live.view(db, show, current_user.user_id)
    result["you_run_it"] = yours
    result["bench"] = await live.bench(db, show) if yours and live.is_live(show) else []
    return result


async def _control(db: AsyncSession, user: TokenData, world_id: str, show_id: str):
    world = await _world(db, user, world_id)
    show = await _show(db, world_id, show_id)
    await require_world_write_access(db, user, world_id, show.federation_id)
    return world, show


async def _run(db: AsyncSession, world: WorldDB, show: ShowDB, action) -> Dict[str, Any]:
    async with get_world_lock(world.id):
        try:
            if await lock_world_for_tick(db, world.id) is None:
                raise ValueError("World not found")
            await db.refresh(show)
            async with llm_policy.world_scope(db, world):
                result = action()
                if inspect.isawaitable(result):
                    result = await result
        except ValueError as e:
            raise await _fail(db, e) from e
        await db.commit()
    result["you_run_it"] = True
    result["bench"] = await live.bench(db, show) if live.is_live(show) else []
    return result


@router.post("/worlds/{world_id}/live/{show_id}/start")
async def api_go_live(
    world_id: str,
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    world, show = await _control(db, current_user, world_id, show_id)
    return await _run(db, world, show, lambda: live.start(db, world, show))


@router.post("/worlds/{world_id}/live/{show_id}/next")
async def api_next_segment(
    world_id: str,
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Run the next segment; after the last one, the show is over."""
    world, show = await _control(db, current_user, world_id, show_id)
    return await _run(db, world, show, lambda: live.step(db, world, show, live.narrative_logger(db, world)))


@router.post("/worlds/{world_id}/live/{show_id}/audible")
async def api_audible(
    world_id: str,
    show_id: str,
    data: AudibleRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    world, show = await _control(db, current_user, world_id, show_id)
    return await _run(db, world, show, lambda: live.call_audible(
        db, world, show, data.kind, wrestler_id=data.wrestler_id, for_wrestler_id=data.for_wrestler_id))


@router.post("/worlds/{world_id}/live/{show_id}/react")
async def api_react(
    world_id: str,
    show_id: str,
    data: ReactRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    await _world(db, current_user, world_id)
    show = await _show(db, world_id, show_id)
    async with get_world_lock(world_id):
        await db.refresh(show)
        try:
            result = await live.react(db, show, current_user.user_id, data.segment_id, data.reaction)
        except ValueError as e:
            raise await _fail(db, e) from e
        await db.commit()
    result["you_run_it"] = await _promoter_federation(db, current_user, world_id) == show.federation_id
    return result
