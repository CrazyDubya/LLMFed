"""Card forecast: a booked show's likely ratings, house and money, before it runs."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import require_federation_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import forecast_service
from models.game_models import ShowDB

router = APIRouter(prefix="/game", tags=["game-forecast"])


@router.get("/shows/{show_id}/forecast")
async def api_show_forecast(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The promotion's own read: money and planned finishes stay with whoever can read the federation."""
    show = await db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    await require_federation_read_access(db, current_user, show.world_id, show.federation_id)
    try:
        return await forecast_service.forecast(db, show)
    except forecast_service.ForecastError as e:
        raise HTTPException(status_code=409, detail=str(e))
