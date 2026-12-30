"""Briefcases: who holds one, where they could cash in, and the cash-in itself. The promoter's own screen."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs, briefcase_service
from game_service.snapshot_service import get_world_lock
from game_service.world_service import get_federation, lock_world_for_tick
from models.game_models import GameFederationDB, ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-briefcase"])
BUSY = "The world is already advancing. Wait for it to finish, or stop it."


class CashIn(BaseModel):
    show_id: str = Field(min_length=1, max_length=64)
    # Which briefcase, when the promotion has more than one out
    briefcase_id: Optional[str] = Field(default=None, max_length=64)


def _fed(db: Session, user: TokenData, federation_id: str) -> tuple[WorldDB, GameFederationDB]:
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, user, fed.world_id, federation_id)
    return db.get(WorldDB, fed.world_id), fed


def _view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    view = briefcase_service.for_federation(db, fed.id, world.current_game_date)
    for case, row in zip(briefcase_service.all_active(db, fed.id), view["briefcases"]):
        row["cash_in_shows"] = briefcase_service.cash_in_shows(db, case, world)
    return view


@router.get("/federations/{federation_id}/briefcase")
def api_briefcase(federation_id: str, current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Each division's briefcase, the shows where it could be cashed in, and past briefcases."""
    world, fed = _fed(db, current_user, federation_id)
    return _view(db, world, fed)


@router.post("/federations/{federation_id}/briefcase/cash-in")
def api_cash_in(federation_id: str, data: CashIn, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Cash in on a show: a title match right after the champion's match (next, on a live night)."""
    world, fed = _fed(db, current_user, federation_id)
    if advance_jobs.is_busy(world.id):
        raise HTTPException(status_code=409, detail=BUSY)
    with get_world_lock(world.id):
        if advance_jobs.is_busy(world.id):
            raise HTTPException(status_code=409, detail=BUSY)
        try:
            world = lock_world_for_tick(db, world.id)
            if world is None:
                raise ValueError("World not found")
            cases = [c for c in briefcase_service.all_active(db, fed.id) if data.briefcase_id in (None, c.id)]
            show = db.get(ShowDB, data.show_id)
            if not cases:
                raise ValueError("Your promotion doesn't hold that briefcase" if data.briefcase_id
                                 else "Your promotion doesn't hold a briefcase")
            if len(cases) > 1:
                raise ValueError("Two briefcases are out; say which one to cash in")
            if show is None or show.world_id != world.id:
                raise ValueError("That show isn't in this world")
            briefcase_service.cash_in(db, world, show, cases[0])
        except ValueError as e:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(e)) from e
        db.commit()
    return _view(db, world, fed)
