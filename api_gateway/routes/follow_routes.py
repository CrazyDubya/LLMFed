"""Follow wrestlers: a person's list for a world, and following or unfollowing one wrestler."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import can_read_federation, can_read_world
from api_gateway.security import TokenData, get_current_user
from game_service import follow_service, invite_service
from models.game_models import GameWrestlerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-follows"])


async def _can_see_world(db: AsyncSession, user: TokenData, world_id: str) -> bool:
    return await can_read_world(db, user, world_id) or await invite_service.is_watching(db, world_id, user.user_id)


async def _wrestler(db: AsyncSession, user: TokenData, wrestler_id: str) -> GameWrestlerDB:
    w = await db.get(GameWrestlerDB, wrestler_id)
    if w is None or not await _can_see_world(db, user, w.world_id):
        raise HTTPException(status_code=404, detail="Wrestler not found")
    return w


@router.get("/worlds/{world_id}/follows")
async def api_follows(
    world_id: str, current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The wrestlers you follow in this world and where each one stands."""
    if await db.get(WorldDB, world_id) is None or not await _can_see_world(db, current_user, world_id):
        raise HTTPException(status_code=404, detail="World not found")

    async def _can_see_books(fid):
        return bool(fid) and await can_read_federation(db, current_user, world_id, fid)

    return await follow_service.view(db, current_user.user_id, world_id, _can_see_books)


@router.get("/wrestlers/{wrestler_id}/follow")
async def api_follow_state(
    wrestler_id: str, current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    w = await _wrestler(db, current_user, wrestler_id)
    return {"wrestler_id": w.id, "following": await follow_service.is_following(db, current_user.user_id, w.id)}


@router.put("/wrestlers/{wrestler_id}/follow")
async def api_follow(
    wrestler_id: str, current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Follow a wrestler. Following one you already follow changes nothing."""
    w = await _wrestler(db, current_user, wrestler_id)
    try:
        await follow_service.follow(db, current_user.user_id, w)
    except follow_service.FollowError as e:
        raise HTTPException(status_code=409, detail=str(e))
    await db.commit()
    return {"wrestler_id": w.id, "following": True}


@router.delete("/wrestlers/{wrestler_id}/follow")
async def api_unfollow(
    wrestler_id: str, current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    w = await _wrestler(db, current_user, wrestler_id)
    await follow_service.unfollow(db, current_user.user_id, w.id)
    await db.commit()
    return {"wrestler_id": w.id, "following": False}
