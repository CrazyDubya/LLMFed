"""Celebrity guests on a show: the pool, a booking, and calling it off."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import celebrity_service
from game_service.world_service import lock_world_for_tick
from models.game_models import ShowDB

router = APIRouter(prefix="/game", tags=["game-celebrities"])


class CelebrityBooking(BaseModel):
    celebrity: str
    role: str = "ringside"


async def _show(db: AsyncSession, show_id: str) -> ShowDB:
    show = await db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


@router.get("/shows/{show_id}/celebrity")
async def api_celebrity_options(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Who could appear, who is booked and whether fans are tired of celebrities. Federation readers only."""
    show = await _show(db, show_id)
    await require_federation_read_access(db, current_user, show.world_id, show.federation_id)
    return await celebrity_service.options(db, show)


@router.post("/shows/{show_id}/celebrity", status_code=201)
async def api_book_celebrity(
    show_id: str,
    data: CelebrityBooking,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Book a celebrity for your show. The fee is paid when the show runs."""
    show = await _show(db, show_id)
    await require_world_write_access(db, current_user, show.world_id, show.federation_id)
    await lock_world_for_tick(db, show.world_id)
    try:
        row = await celebrity_service.book(db, show, data.celebrity, data.role)
    except celebrity_service.CelebrityError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    return celebrity_service.serialize(row)


@router.delete("/shows/{show_id}/celebrity")
async def api_cancel_celebrity(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Call off the show's celebrity. Nothing is paid."""
    show = await _show(db, show_id)
    await require_world_write_access(db, current_user, show.world_id, show.federation_id)
    await lock_world_for_tick(db, show.world_id)
    try:
        row = await celebrity_service.cancel(db, show)
    except celebrity_service.CelebrityError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    return celebrity_service.serialize(row)
