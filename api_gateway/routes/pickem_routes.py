from sqlalchemy.ext.asyncio import AsyncSession
"""Pick'em: call match winners on upcoming shows and see the world's leaderboard."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import can_read_world
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service
from game_service import pickem_service as pickem
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-pickem"])


class PickRequest(BaseModel):
    wrestler_id: str = Field(min_length=1, max_length=64)


async def _world(db: AsyncSession, user: TokenData, world_id: str) -> WorldDB:
    """Players and watchers can play pick'em. Anyone else gets 404, as if the world weren't there."""
    world = await db.get(WorldDB, world_id)
    if world is None or not (await can_read_world(db, user, world_id)
                             or await invite_service.is_watching(db, world_id, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


async def _fail(db: AsyncSession, e: ValueError) -> HTTPException:
    await db.rollback()
    text = str(e)
    return HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)


@router.get("/worlds/{world_id}/pickem")
async def api_pickem_home(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Shows open for picks and the world's leaderboard."""
    await _world(db, current_user, world_id)
    board = await pickem.leaderboard(db, world_id, current_user.user_id)
    result = {"upcoming": await pickem.upcoming(db, world_id, current_user.user_id), **board}
    await db.commit()
    return result


@router.get("/worlds/{world_id}/pickem/shows/{show_id}")
async def api_pickem_card(
    world_id: str,
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    await _world(db, current_user, world_id)
    try:
        result = await pickem.card(db, world_id, show_id, current_user.user_id)
    except ValueError as e:
        raise await _fail(db, e) from e
    await db.commit()
    return result


@router.put("/worlds/{world_id}/pickem/shows/{show_id}/matches/{match_id}")
async def api_make_pick(
    world_id: str,
    show_id: str,
    match_id: str,
    data: PickRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Call the winner of one match, or change your call, until the show runs."""
    await _world(db, current_user, world_id)
    try:
        await pickem.make_pick(db, world_id, current_user.user_id, show_id, match_id, data.wrestler_id)
        result = await pickem.card(db, world_id, show_id, current_user.user_id)
    except ValueError as e:
        raise await _fail(db, e) from e
    await db.commit()
    return result


@router.delete("/worlds/{world_id}/pickem/shows/{show_id}/matches/{match_id}", status_code=204)
async def api_clear_pick(
    world_id: str,
    show_id: str,
    match_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Take back a call before the show runs. Clearing a pick you never made is fine too."""
    await _world(db, current_user, world_id)
    try:
        await pickem.clear_pick(db, world_id, current_user.user_id, show_id, match_id)
    except ValueError as e:
        raise await _fail(db, e) from e
    await db.commit()
    return Response(status_code=204)
