from sqlalchemy.ext.asyncio import AsyncSession
"""Briefcases: who holds one, where they could cash in, and the cash-in itself. The promoter's own screen."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import briefcase_service
from game_service.world_service import get_federation
from models.game_models import GameFederationDB, ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-briefcase"])


class CashIn(BaseModel):
    show_id: str = Field(min_length=1, max_length=64)


async def _fed(db: AsyncSession, user: TokenData, federation_id: str) -> tuple[WorldDB, GameFederationDB]:
    try:
        fed = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, user, fed.world_id, federation_id)
    return await db.get(WorldDB, fed.world_id), fed


async def _view(db: AsyncSession, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    view = await briefcase_service.for_federation(db, fed.id, world.current_game_date)
    case = await briefcase_service.active(db, fed.id)
    view["cash_in_shows"] = await briefcase_service.cash_in_shows(db, case, world) if case else []
    return view


@router.get("/federations/{federation_id}/briefcase")
async def api_briefcase(federation_id: str, current_user: TokenData = Depends(get_current_user),
                  db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The promotion's briefcase, the shows where it could be cashed in, and past briefcases."""
    world, fed = await _fed(db, current_user, federation_id)
    return await _view(db, world, fed)


@router.post("/federations/{federation_id}/briefcase/cash-in")
async def api_cash_in(federation_id: str, data: CashIn, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Cash in on a show: a title match right after the champion's match (next, on a live night)."""
    world, fed = await _fed(db, current_user, federation_id)
    case = await briefcase_service.active(db, fed.id)
    show = await db.get(ShowDB, data.show_id)
    try:
        if case is None:
            raise ValueError("Your promotion doesn't hold a briefcase")
        if show is None or show.world_id != world.id:
            raise ValueError("That show isn't in this world")
        await briefcase_service.cash_in(db, world, show, case)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    return await _view(db, world, fed)
