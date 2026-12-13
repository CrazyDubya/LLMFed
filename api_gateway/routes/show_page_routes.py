"""Pages to share: a show with its poster, and a title's history.

Like a show's card, these are reads any signed-in player may open; there is
no public link.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import TokenData, get_current_user
from game_service import show_page_service
from models.game_models import ChampionshipDB, ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-pages"])


@router.get("/shows/{show_id}/page")
def api_show_page(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    show = db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    return show_page_service.show_page(db, show)


@router.get("/championships/{championship_id}/page")
def api_title_page(
    championship_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    title = db.get(ChampionshipDB, championship_id)
    if title is None:
        raise HTTPException(status_code=404, detail="Championship not found")
    world = db.get(WorldDB, title.world_id)
    return show_page_service.title_page(db, title, world.current_game_date if world else None)
