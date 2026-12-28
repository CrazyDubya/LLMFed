"""Pick'em: call match winners on upcoming shows and see the world's leaderboard."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.route_guards import require_readable_world_dep
from api_gateway.routes._common import rollback_value_error
from api_gateway.security import TokenData, get_current_user
from game_service import pickem_service as pickem
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-pickem"])


class PickRequest(BaseModel):
    wrestler_id: str = Field(min_length=1, max_length=64)


@router.get("/worlds/{world_id}/pickem")
def api_pickem_home(
    world_id: str,
    _world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Shows open for picks and the world's leaderboard."""
    board = pickem.leaderboard(db, world_id, current_user.user_id)
    result = {"upcoming": pickem.upcoming(db, world_id, current_user.user_id), **board}
    db.commit()
    return result


@router.get("/worlds/{world_id}/pickem/shows/{show_id}")
def api_pickem_card(
    world_id: str,
    show_id: str,
    _world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    try:
        result = pickem.card(db, world_id, show_id, current_user.user_id)
    except ValueError as e:
        raise rollback_value_error(db, e) from e
    db.commit()
    return result


@router.put("/worlds/{world_id}/pickem/shows/{show_id}/matches/{match_id}")
def api_make_pick(
    world_id: str,
    show_id: str,
    match_id: str,
    data: PickRequest,
    _world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Call the winner of one match, or change your call, until the show runs."""
    try:
        pickem.make_pick(db, world_id, current_user.user_id, show_id, match_id, data.wrestler_id)
        result = pickem.card(db, world_id, show_id, current_user.user_id)
    except ValueError as e:
        raise rollback_value_error(db, e) from e
    db.commit()
    return result


@router.delete("/worlds/{world_id}/pickem/shows/{show_id}/matches/{match_id}", status_code=204)
def api_clear_pick(
    world_id: str,
    show_id: str,
    match_id: str,
    _world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Response:
    """Take back a call before the show runs. Clearing a pick you never made is fine too."""
    try:
        pickem.clear_pick(db, world_id, current_user.user_id, show_id, match_id)
    except ValueError as e:
        raise rollback_value_error(db, e) from e
    db.commit()
    return Response(status_code=204)
