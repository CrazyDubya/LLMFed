from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import TokenData, get_current_user
from models.core_models import PlayerDB, WorldDB
from models.federation_models import GameFederationDB
from game_service.world_service import get_federation, get_player_for_user, get_world, require_federation_owner


def require_world_write_access(
    db: Session, user: TokenData, world_id: str, federation_id: str | None = None,
) -> None:
    """Require control of a world federation or membership for an unscoped write."""
    if federation_id:
        try:
            player = require_federation_owner(db, user.user_id, federation_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e))
        except PermissionError as e:
            raise HTTPException(status_code=403, detail=str(e))
        if player.world_id != world_id:
            raise HTTPException(status_code=403, detail="Federation does not belong to this world")
    elif user.role != "admin":
        try:
            get_player_for_user(db, user.user_id, world_id)
        except ValueError as e:
            raise HTTPException(status_code=403, detail=str(e))


def can_read_world(db: Session, user: TokenData, world_id: str | None) -> bool:
    """True for an admin or a player in the world."""
    if user.role == "admin":
        return True
    if world_id is None:
        return False
    try:
        get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        return False
    return True


def require_world_read_access(db: Session, user: TokenData, world_id: str | None) -> None:
    """Private reads: a player in the world, or an admin. Anyone else gets 404, as if it weren't there."""
    if not can_read_world(db, user, world_id):
        raise HTTPException(status_code=404, detail="World not found")


def can_read_federation(db: Session, user: TokenData, world_id: str | None, federation_id: str | None) -> bool:
    """A federation's private reads: an admin, the player who runs it, or, for an AI-run federation,
    any player in the world. A rival promoter can't read another player's federation."""
    if user.role == "admin":
        return True
    if world_id is None or federation_id is None:
        return False
    owners = {user_id for (user_id,) in db.query(PlayerDB.user_id).filter(
        PlayerDB.world_id == world_id,
        PlayerDB.federation_id == federation_id,
        PlayerDB.player_type == "promoter",
        PlayerDB.is_active.is_(True),
    )}
    if owners:
        return user.user_id in owners
    return can_read_world(db, user, world_id)


def require_federation_read_access(
    db: Session, user: TokenData, world_id: str | None, federation_id: str | None,
) -> None:
    """Anyone who can't read the federation gets 404, as if it weren't there."""
    if not can_read_federation(db, user, world_id, federation_id):
        raise HTTPException(status_code=404, detail="Federation not found")


def get_engine_dependency(request: Request):
    """
    Dependency to get the core engine from the application state instead of
    a global singleton.
    """
    return request.app.state.engine


def get_llm_dependency(request: Request):
    """
    Dependency to get the LLM abstraction from the application state.
    """
    return getattr(request.app.state, 'llm', None)


def require_host_if_shared(db: Session, user: TokenData, world_id: str, what: str) -> None:
    """In a multiplayer world, only the host (or an admin) may do this; elsewhere anyone in it may.

    Call after the usual membership check. ``what`` finishes "Only the host can ...".
    """
    from game_service import invite_service, turn_service

    if user.role == "admin":
        return
    world = db.get(WorldDB, world_id)
    if world is None or not turn_service.is_shared(world):
        return
    if not invite_service.is_host(world, user.user_id):
        raise HTTPException(status_code=403, detail=f"Only the host can {what} in a shared world.")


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
    """Require an existing federation that the current user can write to."""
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
    """Require an owned federation and return it together with its world."""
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


def get_world_and_player_dep(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> tuple[WorldDB, PlayerDB | None]:
    """Resolve a world and the current user's player (or None for admins)."""
    try:
        world = get_world(db, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")
    try:
        player = get_player_for_user(db, current_user.user_id, world_id)
    except ValueError:
        if current_user.role != "admin":
            raise HTTPException(status_code=404, detail="No player in this world")
        player = None
    return world, player
