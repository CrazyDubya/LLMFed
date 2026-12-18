from sqlalchemy.ext.asyncio import AsyncSession
"""Guided first month: a new promoter's goals, the coach line on Home and nudges."""

from typing import Any, Dict, Tuple

from fastapi import APIRouter, Depends, HTTPException

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import first_month_service as first_month
from game_service import season_service
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-first-month"])


async def _mine(db: AsyncSession, user: TokenData, world_id: str) -> Tuple[WorldDB, str]:
    """Only a promoter in this world, for their own promotion. Anyone else gets 404."""
    fed = await season_service.promoter_federation(db, world_id, user.user_id)
    world = await db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    await require_world_write_access(db, user, world_id, fed)
    return world, fed


@router.get("/worlds/{world_id}/first-month")
async def api_first_month(world_id: str, current_user: TokenData = Depends(get_current_user),
                    db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    if await first_month.ensure(db, world, fed):
        await db.commit()
    return await first_month.view(db, world, fed)


@router.post("/worlds/{world_id}/first-month/dismiss")
async def api_dismiss_first_month(world_id: str, current_user: TokenData = Depends(get_current_user),
                            db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _mine(db, current_user, world_id)
    await first_month.ensure(db, world, fed)
    try:
        first_month.dismiss(world, fed)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    await db.commit()
    return await first_month.view(db, world, fed)
