from sqlalchemy.ext.asyncio import AsyncSession
"""Timeline compare routes: line up two branches of the same world."""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException

from agent_service.database import get_db
from api_gateway.security import get_current_user, TokenData
from game_service.timeline_service import compare_worlds, related_timelines
from game_service.world_service import get_player_for_user

router = APIRouter(prefix="/game/worlds", tags=["timelines"])


async def _require_player(db: AsyncSession, user_id: str, world_id: str) -> None:
    try:
        await get_player_for_user(db, user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")


@router.get("/{world_id}/timelines")
async def api_related_timelines(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Your other worlds, branches of this one's first world listed first."""
    await _require_player(db, current_user.user_id, world_id)
    return await related_timelines(db, current_user.user_id, world_id)


@router.get("/{world_id}/compare/{other_world_id}")
async def api_compare_timelines(
    world_id: str,
    other_world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """How two of your worlds differ since they split. You must play in both."""
    for wid in (world_id, other_world_id):
        await _require_player(db, current_user.user_id, wid)
    try:
        return await compare_worlds(db, world_id, other_world_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
