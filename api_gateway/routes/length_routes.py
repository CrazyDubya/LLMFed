"""Length sweet spot: a suggested length for a match between these wrestlers."""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
from api_gateway.security import TokenData, get_current_user
from core_engine.match_rating import sweet_spot_minutes
from models.game_models import GameWrestlerDB, WrestlerStatsDB

router = APIRouter(prefix="/game", tags=["game-length"])


@router.get("/worlds/{world_id}/length-sweet-spot")
def api_length_sweet_spot(world_id: str, wrestler_ids: List[str] = Query(...), main_event: bool = False,
                          current_user: TokenData = Depends(get_current_user),
                          db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Minutes and the reasons for them; the stats behind it stay private."""
    require_world_read_access(db, current_user, world_id)
    ids = list(dict.fromkeys(wrestler_ids))[:10]
    wrestlers = db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world_id,
                                                GameWrestlerDB.id.in_(ids)).all()
    if len(wrestlers) != len(ids) or len(ids) < 2:
        raise HTTPException(status_code=404, detail="Pick two or more wrestlers from this world")
    stats = db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_(ids)).all()
    return sweet_spot_minutes(stats, main_event=main_event, conditions=[w.condition for w in wrestlers])
