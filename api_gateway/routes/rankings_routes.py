"""Division rankings and number-one contenders for a promotion."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import can_read_world
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service, rankings_service
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-rankings"])


@router.get("/federations/{federation_id}/rankings")
async def api_rankings(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Players and watchers read a promotion's rankings. Anyone else gets 404."""
    fed = await db.get(GameFederationDB, federation_id)
    world = await db.get(WorldDB, fed.world_id) if fed else None
    if fed is None or world is None or not (
            await can_read_world(db, current_user, world.id)
            or await invite_service.is_watching(db, world.id, current_user.user_id)):
        raise HTTPException(status_code=404, detail="Federation not found")
    return await rankings_service.rankings(db, fed, world.current_game_date)
