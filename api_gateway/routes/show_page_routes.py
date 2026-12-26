"""Pages to share: a show with its poster, a title's history, a wrestler's page and the record book.

Like a show's card, these are reads any signed-in player may open; there is
no public link.
"""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import TokenData, get_current_user
from api_gateway.route_guards import require_readable_world_dep
from game_service import record_book, show_page_service
from models.game_models import ChampionshipDB, GameWrestlerDB, ShowDB, WorldDB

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


@router.get("/wrestlers/{wrestler_id}/page")
def api_wrestler_page(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Record, streaks, titles, best matches, rivals and allies. Nothing backstage."""
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    world = require_readable_world_dep(wrestler.world_id, current_user=current_user, db=db)
    return record_book.wrestler_page(db, wrestler, world.current_game_date)


@router.get("/worlds/{world_id}/records")
def api_record_book(
    world_id: str,
    world: WorldDB = Depends(require_readable_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Longest reigns, best-rated matches, longest win streaks and most wins."""
    return record_book.record_book(db, world_id, world.current_game_date)
