from sqlalchemy.ext.asyncio import AsyncSession
"""Legends: a world's past, written at creation (title lineages, retired legends, the Hall of Fame)."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from agent_service.database import get_db
from api_gateway.dependencies import can_read_world
from api_gateway.security import TokenData, get_current_user
from game_service import history_service, invite_service
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-history"])


@router.get("/worlds/{world_id}/history")
async def api_world_history(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Players and watchers read the world's past. Anyone else gets 404."""
    world = await db.get(WorldDB, world_id)
    if world is None or not (await can_read_world(db, current_user, world_id)
                             or await invite_service.is_watching(db, world_id, current_user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return await history_service.view(db, world)
