"""Post-match interviews on a promoter's own show: what can be cut, an AI draft, and the interview itself."""

from typing import Any
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import interview_service, llm_policy
from models.game_models import GameNarrativeLogDB, GameWrestlerDB, ShowDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-interviews"])


class InterviewBase(BaseModel):
    match_id: str = Field(min_length=1, max_length=64)
    wrestler_id: str = Field(min_length=1, max_length=64)
    call: str = Field(default="none", max_length=12)
    target_wrestler_id: str | None = Field(default=None, max_length=64)


class InterviewCut(InterviewBase):
    content: str = Field(min_length=interview_service.MIN_CHARS, max_length=interview_service.MAX_CHARS)


def _show(db: Session, user: TokenData, show_id: str) -> tuple[WorldDB, ShowDB]:
    show = db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    require_world_write_access(db, user, show.world_id, show.federation_id)
    return db.get(WorldDB, show.world_id), show


def _logger(db: Session, world: WorldDB) -> Callable:
    def log_event(event_type: str, description: str, involved: list = None, importance: int = 5):
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
            event_type=event_type, description=description, involved_entities=involved or [],
            importance=importance,
        ))
    return log_event


def _view(db: Session, world: WorldDB, show: ShowDB) -> dict[str, Any]:
    matches = interview_service.open_matches(db, world, show)
    targets: dict[str, Any] = {}
    for m in matches:
        if not m["can_interview"]:
            continue
        for s in m["speakers"]:
            if s["id"] not in targets:
                w = db.get(GameWrestlerDB, s["id"])
                targets[s["id"]] = interview_service.call_targets(db, world, show, w) if w else []
    return {"show_id": show.id, "matches": matches, "call_targets": targets,
            "window_days": interview_service.WINDOW_DAYS}


@router.get("/shows/{show_id}/interviews")
def api_interviews(show_id: str, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> dict[str, Any]:
    """This show's matches, who could speak after each, and interviews already cut."""
    world, show = _show(db, current_user, show_id)
    return _view(db, world, show)


@router.post("/shows/{show_id}/interviews/draft")
def api_interview_draft(show_id: str, data: InterviewBase, current_user: TokenData = Depends(get_current_user),
                        db: Session = Depends(get_db_sync)) -> dict[str, Any]:
    """Words to start from, written by the AI when it's on (templates otherwise). Nothing is saved."""
    world, show = _show(db, current_user, show_id)
    try:
        with llm_policy.world_scope(db, world):
            result = interview_service.draft(db, world, show, match_id=data.match_id, wrestler_id=data.wrestler_id,
                                             call=data.call, target_wrestler_id=data.target_wrestler_id)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return result


@router.post("/shows/{show_id}/interviews")
def api_interview_cut(show_id: str, data: InterviewCut, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> dict[str, Any]:
    """Cut the interview: it's judged, popularity moves, and any call-out or demand goes to the Locker Room."""
    world, show = _show(db, current_user, show_id)
    try:
        with llm_policy.world_scope(db, world):
            interview = interview_service.cut(
                db, world, show, match_id=data.match_id, wrestler_id=data.wrestler_id, content=data.content,
                call=data.call, target_wrestler_id=data.target_wrestler_id, log_event=_logger(db, world),
            )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return {"interview": interview_service.serialize(db, interview), **_view(db, world, show)}
