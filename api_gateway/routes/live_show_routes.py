"""Live show night: run a show segment by segment, call audibles, and follow along."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway import websocket_hub
from api_gateway.dependencies import can_read_world, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import invite_service, llm_policy
from game_service import live_show_service as live
from game_service.snapshot_service import get_world_lock
from game_service.world_service import lock_world_for_tick
from models.core_models import PlayerDB
from models.game_models import ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-live-show"])


class AudibleRequest(BaseModel):
    kind: str = Field(pattern=r"^(cut_short|run_in|change_finish|go_long|send_doctor|swap_next|cut_to_promo)$")
    wrestler_id: Optional[str] = Field(default=None, max_length=64)
    for_wrestler_id: Optional[str] = Field(default=None, max_length=64)


class ReactRequest(BaseModel):
    segment_id: str = Field(min_length=1, max_length=64)
    reaction: str = Field(pattern=r"^(cheer|boo|fire|sleep)$")


def _world(db: Session, user: TokenData, world_id: str) -> WorldDB:
    """Players and watchers follow live shows. Anyone else gets 404, as if the world weren't there."""
    world = db.get(WorldDB, world_id)
    if world is None or not (can_read_world(db, user, world_id)
                             or invite_service.is_watching(db, world_id, user.user_id)):
        raise HTTPException(status_code=404, detail="World not found")
    return world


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


def _fail(db: Session, e: ValueError) -> HTTPException:
    db.rollback()
    text = str(e)
    return HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)


@router.get("/worlds/{world_id}/live")
def api_tonight(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, List[Dict[str, Any]]]:
    """Shows running live now, and your own shows that can go live tonight."""
    world = _world(db, current_user, world_id)
    return {"shows": live.tonight(db, world, _promoter_federation(db, current_user, world_id))}


@router.get("/worlds/{world_id}/live/{show_id}")
def api_live_view(
    world_id: str,
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The night so far. A show that hasn't gone live is visible only to the promoter who books it."""
    _world(db, current_user, world_id)
    show = _show(db, world_id, show_id)
    yours = _promoter_federation(db, current_user, world_id) == show.federation_id
    if not show.live_state and not yours and current_user.role != "admin":
        raise HTTPException(status_code=404, detail="Show not found")
    result = live.view(db, show, current_user.user_id)
    result["you_run_it"] = yours
    result["bench"] = live.bench(db, show) if yours and live.is_live(show) else []
    return result


def _control(db: Session, user: TokenData, world_id: str, show_id: str):
    world = _world(db, user, world_id)
    show = _show(db, world_id, show_id)
    require_world_write_access(db, user, world_id, show.federation_id)
    return world, show


def _promoter_user_ids(db: Session, world_id: str, federation_id: Optional[str]) -> List[str]:
    if not federation_id:
        return []
    rows = db.query(PlayerDB.user_id).filter(
        PlayerDB.world_id == world_id,
        PlayerDB.federation_id == federation_id,
        PlayerDB.player_type == "promoter",
        PlayerDB.is_active.is_(True),
    ).all()
    return [uid for (uid,) in rows if uid]


def _run_action(db: Session, user: TokenData, world_id: str, show_id: str, action) -> tuple[
    Dict[str, Any], Dict[str, Any], List[str], Dict[str, str], Optional[str]
]:
    world, show = _control(db, user, world_id, show_id)
    with get_world_lock(world.id):
        try:
            if lock_world_for_tick(db, world.id) is None:
                raise ValueError("World not found")
            db.refresh(show)
            done_before = set((show.live_state or {}).get("done") or [])
            with llm_policy.world_scope(db, world):
                result = action(world, show)
        except ValueError as e:
            raise _fail(db, e) from e
        db.commit()
    done_after = list((show.live_state or {}).get("done") or [])
    completed_segment_id = next((sid for sid in reversed(done_after) if sid not in done_before), None)
    reacted_map = dict((show.live_state or {}).get("reacted") or {})
    owners = _promoter_user_ids(db, world_id, show.federation_id)
    public_view = dict(result)
    result["you_run_it"] = True
    result["bench"] = live.bench(db, show) if live.is_live(show) else []
    return result, public_view, owners, reacted_map, completed_segment_id


@router.post("/worlds/{world_id}/live/{show_id}/start")
async def api_go_live(
    world_id: str,
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    result, public_view, owners, reacted_map, _ = await run_in_threadpool(
        _run_action, db, current_user, world_id, show_id, lambda world, show: live.start(db, world, show),
    )
    await websocket_hub.publish_live_show_started(world_id, public_view, owners, reacted_map)
    return result


@router.post("/worlds/{world_id}/live/{show_id}/next")
async def api_next_segment(
    world_id: str,
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Run the next segment; after the last one, the show is over."""
    result, public_view, owners, reacted_map, completed_seg_id = await run_in_threadpool(
        _run_action, db, current_user, world_id, show_id,
        lambda world, show: live.step(db, world, show, live.narrative_logger(db, world), release_lock_for_llm=True),
    )
    await websocket_hub.publish_live_segment_done(world_id, public_view, completed_seg_id, owners, reacted_map)
    return result


@router.post("/worlds/{world_id}/live/{show_id}/audible")
async def api_audible(
    world_id: str,
    show_id: str,
    data: AudibleRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    result, public_view, owners, reacted_map, _ = await run_in_threadpool(
        _run_action, db, current_user, world_id, show_id,
        lambda world, show: live.call_audible(
            db, world, show, data.kind, wrestler_id=data.wrestler_id, for_wrestler_id=data.for_wrestler_id,
        ),
    )
    next_seg = next((s for s in public_view.get("segments") or [] if s.get("status") == "next"), None)
    await websocket_hub.publish_live_audible_called(
        world_id,
        public_view,
        next_seg["segment_id"] if next_seg else None,
        next_seg.get("audible") if next_seg else None,
        owners,
        reacted_map,
    )
    return result


def _react_sync(
    db: Session, user: TokenData, world_id: str, show_id: str, data: ReactRequest,
) -> tuple[Dict[str, Any], Dict[str, int], Dict[str, str], str, str]:
    _world(db, user, world_id)
    show = _show(db, world_id, show_id)
    with get_world_lock(world_id):
        db.refresh(show)
        try:
            result = live.react(db, show, user.user_id, data.segment_id, data.reaction)
        except ValueError as e:
            raise _fail(db, e) from e
        db.commit()
    state = show.live_state or {}
    counts = dict((state.get("reactions") or {}).get(data.segment_id) or {})
    reacted_map = dict(state.get("reacted") or {})
    seg_title = next(
        (s["title"] for s in result.get("segments") or [] if s.get("segment_id") == data.segment_id),
        "segment",
    )
    result["you_run_it"] = _promoter_federation(db, user, world_id) == show.federation_id
    return result, counts, reacted_map, seg_title, show.name


class TroubleRequest(BaseModel):
    choice: str = Field(max_length=30)


@router.post("/worlds/{world_id}/live/{show_id}/trouble")
async def api_trouble(
    world_id: str,
    show_id: str,
    data: TroubleRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Something went wrong at the building: the promoter's one choice about it."""
    result, public_view, owners, reacted_map, _ = await run_in_threadpool(
        _run_action, db, current_user, world_id, show_id,
        lambda world, show: live.answer_trouble(db, world, show, data.choice),
    )
    trouble = public_view.get("trouble") or {}
    await websocket_hub.publish_live_audible_called(
        world_id,
        public_view,
        None,
        trouble.get("result") or trouble.get("line"),
        owners,
        reacted_map,
    )
    return result


@router.post("/worlds/{world_id}/live/{show_id}/react")
async def api_react(
    world_id: str,
    show_id: str,
    data: ReactRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    result, counts, reacted_map, seg_title, show_name = await run_in_threadpool(
        _react_sync, db, current_user, world_id, show_id, data,
    )
    await websocket_hub.publish_live_reaction_tally(
        world_id,
        show_id,
        data.segment_id,
        seg_title,
        data.reaction,
        counts,
        reacted_map,
        show_name=show_name,
    )
    return result
