"""The monthly magazine, for anyone who can see the world."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import magazine_service

router = APIRouter(prefix="/game", tags=["game-magazine"])


@router.get("/worlds/{world_id}/magazine")
def api_magazine(world_id: str, month: Optional[str] = Query(default=None, pattern=r"^\d{4}-\d{2}$"),
                 current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The newest issue, or an older month's, and the months there are."""
    require_world_read_access(db, current_user, world_id)
    return magazine_service.read(db, world_id, month)
