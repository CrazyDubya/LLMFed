"""Promoter achievements, read from a promotion's real results."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import achievement_service
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-achievements"])


@router.get("/federations/{federation_id}/achievements")
async def api_achievements(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Every achievement, earned or not. Federation readers only."""
    fed = await db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    await require_federation_read_access(db, current_user, fed.world_id, fed.id)
    world = await db.get(WorldDB, fed.world_id)
    return await achievement_service.achievements(db, fed, world.current_game_date if world else None)
