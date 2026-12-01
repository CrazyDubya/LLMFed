from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from api_gateway.security import TokenData
from game_service.world_service import get_player_for_user, require_federation_owner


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
