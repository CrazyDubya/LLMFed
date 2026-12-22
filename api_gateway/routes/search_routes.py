"""World search across wrestlers, promotions, titles, shows, storylines and stables."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import can_read_world
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service, search_service
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-search"])


@router.get("/worlds/{world_id}/search")
async def api_world_search(
    world_id: str,
    q: str = Query(default="", max_length=200),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Players and watchers search the world by name. Anyone else gets 404."""
    world = await db.get(WorldDB, world_id)
    if world is None or not (await can_read_world(db, current_user, world_id)
                             or await invite_service.is_watching(db, world_id, current_user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    try:
        return await search_service.search(db, world_id, q)
    except search_service.SearchError as e:
        raise HTTPException(status_code=422, detail=str(e))
