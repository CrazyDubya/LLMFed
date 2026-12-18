"""Live show night: run a show segment by segment, call audibles, and follow along."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_readable_world_dep, require_world_write_access
from api_gateway.routes._common import rollback_value_error
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy
from game_service import live_show_service as live
from game_service.snapshot_service import get_world_lock
from game_service.world_service import lock_world_for_tick
from models.core_models import PlayerDB
from models.game_models import ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-live-show"])


class AudibleRequest(BaseModel):
    kind: str = Field(pattern=r"^(cut_short|run_in|change_finish)$")
    wrestler_id: Optional[str] = Field(default=None, max_length=64)
    for_wrestler_id: Optional[str] = Field(default=None, max_length=64)


class ReactRequest(BaseModel):
    segment_id: str = Field(min_length=1, max_length=64)
    reaction: str = Field(pattern=r"^(cheer|boo|fire|sleep)$")


def _promoter_federation(db: Session, user: TokenData, world_id: str) -> Optional[str]:
    row = db.query(PlayerDB.federation_id).filter(
        PlayerDB.user_id == user.user_id, PlayerDB.world_id == world_id,
        PlayerDB.player_type == "promoter",
    ).first()
    return row[0] if row else None


def _show(db: Session, world_id: str, show_id: str) -> ShowDB:
    show = db.query(ShowDB).filter(ShowDB.id == show_id, ShowDB.world_id == world_id).first()
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


@router.get("/worlds/{world_id}/live")
def api_tonight(
    world_id: str,
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, List[Dict[str, Any]]]:
    """Shows running live now, and your own shows that can go live tonight."""
    return {"shows": live.tonight(db, world, _promoter_federation(db, current_user, world_id))}


@router.get("/worlds/{world_id}/live/{show_id}")
def api_live_view(
    world_id: str,
    show_id: str,
    _world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The night so far. A show that hasn't gone live is visible only to the promoter who books it."""
    show = _show(db, world_id, show_id)
    yours = _promoter_federation(db, current_user, world_id) == show.federation_id
    if not show.live_state and not yours and current_user.role != "admin":
        raise HTTPException(status_code=404, detail="Show not found")
    result = live.view(db, show, current_user.user_id)
    result["you_run_it"] = yours
    result["bench"] = live.bench(db, show) if yours and live.is_live(show) else []
    return result


def _control(db: Session, user: TokenData, world: WorldDB, show_id: str):
    show = _show(db, world.id, show_id)
    require_world_write_access(db, user, world.id, show.federation_id)
    return world, show


def _run(db: Session, world: WorldDB, show: ShowDB, action) -> Dict[str, Any]:
    with get_world_lock(world.id):
        try:
            if lock_world_for_tick(db, world.id) is None:
                raise ValueError("World not found")
            db.refresh(show)
            with llm_policy.world_scope(db, world):
                result = action()
        except ValueError as e:
            raise rollback_value_error(db, e) from e
        db.commit()
    result["you_run_it"] = True
    result["bench"] = live.bench(db, show) if live.is_live(show) else []
    return result


@router.post("/worlds/{world_id}/live/{show_id}/start")
def api_go_live(
    show_id: str,
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world, show = _control(db, current_user, world, show_id)
    return _run(db, world, show, lambda: live.start(db, world, show))


@router.post("/worlds/{world_id}/live/{show_id}/next")
def api_next_segment(
    show_id: str,
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Run the next segment; after the last one, the show is over."""
    world, show = _control(db, current_user, world, show_id)
    return _run(db, world, show, lambda: live.step(db, world, show, live.narrative_logger(db, world)))


@router.post("/worlds/{world_id}/live/{show_id}/audible")
def api_audible(
    show_id: str,
    data: AudibleRequest,
    world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world, show = _control(db, current_user, world, show_id)
    return _run(db, world, show, lambda: live.call_audible(
        db, world, show, data.kind, wrestler_id=data.wrestler_id, for_wrestler_id=data.for_wrestler_id))


@router.post("/worlds/{world_id}/live/{show_id}/react")
def api_react(
    world_id: str,
    show_id: str,
    data: ReactRequest,
    _world: WorldDB = Depends(require_readable_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    show = _show(db, world_id, show_id)
    with get_world_lock(world_id):
        db.refresh(show)
        try:
            result = live.react(db, show, current_user.user_id, data.segment_id, data.reaction)
        except ValueError as e:
            raise rollback_value_error(db, e) from e
        db.commit()
    result["you_run_it"] = _promoter_federation(db, current_user, world_id) == show.federation_id
    return result
