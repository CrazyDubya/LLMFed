"""Celebrity guests on a show: the pool, a booking, and calling it off."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import celebrity_service
from game_service.world_service import lock_world_for_tick
from models.game_models import ShowDB

router = APIRouter(prefix="/game", tags=["game-celebrities"])


class CelebrityBooking(BaseModel):
    celebrity: str
    role: str = "ringside"
    partner_id: Optional[str] = None  # wrestling: who they team with, and who gets them ready
    trainer_id: Optional[str] = None


def _show(db: Session, show_id: str) -> ShowDB:
    show = db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


@router.get("/shows/{show_id}/celebrity")
def api_celebrity_options(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Who could appear, who is booked and whether fans are tired of celebrities. Federation readers only."""
    show = _show(db, show_id)
    require_federation_read_access(db, current_user, show.world_id, show.federation_id)
    return celebrity_service.options(db, show)


@router.post("/shows/{show_id}/celebrity", status_code=201)
def api_book_celebrity(
    show_id: str,
    data: CelebrityBooking,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Book a celebrity for your show. The fee is paid when the show runs."""
    show = _show(db, show_id)
    require_world_write_access(db, current_user, show.world_id, show.federation_id)
    lock_world_for_tick(db, show.world_id)
    try:
        row = celebrity_service.book(db, show, data.celebrity, data.role, data.partner_id, data.trainer_id)
    except celebrity_service.CelebrityError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return celebrity_service.serialize(row)


@router.delete("/shows/{show_id}/celebrity")
def api_cancel_celebrity(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Call off the show's celebrity. Nothing is paid."""
    show = _show(db, show_id)
    require_world_write_access(db, current_user, show.world_id, show.federation_id)
    lock_world_for_tick(db, show.world_id)
    try:
        row = celebrity_service.cancel(db, show)
    except celebrity_service.CelebrityError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return celebrity_service.serialize(row)
