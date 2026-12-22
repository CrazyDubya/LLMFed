"""The board's quarterly targets for a player-run promotion."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import owner_target_service
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-owner-targets"])


@router.get("/federations/{federation_id}/owner-targets")
async def api_owner_targets(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """This quarter's targets and progress, and how the last quarters were graded. Federation readers only."""
    fed = await db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    await require_federation_read_access(db, current_user, fed.world_id, fed.id)
    world = await db.get(WorldDB, fed.world_id)
    data = await owner_target_service.view(db, fed, world.current_game_date)
    await db.commit()  # a new quarter's targets are set on first read
    return data
