"""Shared FastAPI dependencies for the common "who may touch this?" checks in route files.

Each one does exactly what the hand-written helper it replaces did in its route file,
so a route can declare its guard in the signature instead of repeating it in the body.
"""

from fastapi import Depends, HTTPException
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import can_read_world, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service.world_service import get_federation
from models.core_models import WorldDB
from models.federation_models import GameFederationDB


def require_promoter_world_dep(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> tuple[WorldDB, str]:
    """Only a promoter in this world, for their own promotion. Anyone else gets 404."""
    from game_service import season_service

    fed = season_service.promoter_federation(db, world_id, current_user.user_id)
    world = db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_write_access(db, current_user, world_id, fed)
    return world, fed


def require_owned_federation_dep(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> GameFederationDB:
    """An existing federation that the current user can write to."""
    try:
        federation = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, federation.world_id, federation_id)
    return federation


def require_owned_federation_with_world_dep(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> tuple[WorldDB, GameFederationDB]:
    """An owned federation, together with its world."""
    federation = require_owned_federation_dep(federation_id, current_user=current_user, db=db)
    return db.get(WorldDB, federation.world_id), federation


def require_readable_world_dep(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> WorldDB:
    """Players and watchers can read the world. Anyone else gets 404, as if the world weren't there."""
    from game_service import invite_service

    world = db.get(WorldDB, world_id)
    if world is None or not (
        can_read_world(db, current_user, world_id)
        or invite_service.is_watching(db, world_id, current_user.user_id)
    ):
        raise HTTPException(status_code=404, detail="World not found")
    return world
