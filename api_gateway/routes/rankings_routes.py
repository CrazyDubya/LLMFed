"""Division rankings and number-one contenders for a promotion."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import can_read_world
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service, rankings_service, tag_rankings_service
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-rankings"])


def _readable(db: Session, user: TokenData, federation_id: str):
    fed = db.get(GameFederationDB, federation_id)
    world = db.get(WorldDB, fed.world_id) if fed else None
    if fed is None or world is None or not (
            can_read_world(db, user, world.id) or invite_service.is_watching(db, world.id, user.user_id)):
        raise HTTPException(status_code=404, detail="Federation not found")
    return fed, world


@router.get("/federations/{federation_id}/rankings")
def api_rankings(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Players and watchers read a promotion's rankings. Anyone else gets 404."""
    fed, world = _readable(db, current_user, federation_id)
    return rankings_service.rankings(db, fed, world.current_game_date)


@router.get("/federations/{federation_id}/tag-rankings")
def api_tag_rankings(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Tag team rankings and a contending team for each tag title. Same reach as the rankings."""
    fed, world = _readable(db, current_user, federation_id)
    return tag_rankings_service.tag_rankings(db, fed, world.current_game_date)
