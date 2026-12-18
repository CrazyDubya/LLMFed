"""Briefcases: who holds one, where they could cash in, and the cash-in itself. The promoter's own screen."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_owned_federation_with_world_dep
from game_service import briefcase_service
from models.game_models import GameFederationDB, ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-briefcase"])


class CashIn(BaseModel):
    show_id: str = Field(min_length=1, max_length=64)


def _view(db: Session, world: WorldDB, fed: GameFederationDB) -> Dict[str, Any]:
    view = briefcase_service.for_federation(db, fed.id, world.current_game_date)
    case = briefcase_service.active(db, fed.id)
    view["cash_in_shows"] = briefcase_service.cash_in_shows(db, case, world) if case else []
    return view


@router.get("/federations/{federation_id}/briefcase")
def api_briefcase(
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The promotion's briefcase, the shows where it could be cashed in, and past briefcases."""
    world, fed = world_fed
    return _view(db, world, fed)


@router.post("/federations/{federation_id}/briefcase/cash-in")
def api_cash_in(
    data: CashIn,
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Cash in on a show: a title match right after the champion's match (next, on a live night)."""
    world, fed = world_fed
    case = briefcase_service.active(db, fed.id)
    show = db.get(ShowDB, data.show_id)
    try:
        if case is None:
            raise ValueError("Your promotion doesn't hold a briefcase")
        if show is None or show.world_id != world.id:
            raise ValueError("That show isn't in this world")
        briefcase_service.cash_in(db, world, show, case)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return _view(db, world, fed)
