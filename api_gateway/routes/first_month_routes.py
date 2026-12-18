"""Guided first month: a new promoter's goals, the coach line on Home and nudges."""

from typing import Any, Dict, Tuple

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_promoter_world_dep
from game_service import first_month_service as first_month
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-first-month"])


@router.get("/worlds/{world_id}/first-month")
def api_first_month(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    if first_month.ensure(db, world, fed):
        db.commit()
    return first_month.view(db, world, fed)


@router.post("/worlds/{world_id}/first-month/dismiss")
def api_dismiss_first_month(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                            db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    first_month.ensure(db, world, fed)
    try:
        first_month.dismiss(world, fed)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return first_month.view(db, world, fed)
