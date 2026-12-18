"""Kayfabe press: the writers covering a promoter, their scoops, press conferences and leaks."""

from typing import Any
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import press_service as press
from game_service import season_service
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-press"])


class AnswersRequest(BaseModel):
    answers: dict[str, str] = Field(default_factory=dict, max_length=10)


class LeakRequest(BaseModel):
    reporter_id: str = Field(min_length=1, max_length=64)


def _mine(db: Session, user: TokenData, world_id: str) -> tuple[WorldDB, str]:
    """Only a promoter in this world, for their own promotion. Anyone else gets 404."""
    fed = season_service.promoter_federation(db, world_id, user.user_id)
    world = db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_write_access(db, user, world_id, fed)
    return world, fed


def _act(db: Session, world: WorldDB, fed: str, fn: Callable[[], Any]) -> dict[str, Any]:
    try:
        press.ensure_reporters(db, world)
        fn()
    except ValueError as e:
        db.rollback()
        text = str(e)
        raise HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)
    db.commit()
    result = press.view(db, world, fed)
    db.rollback()
    return result


@router.get("/worlds/{world_id}/press")
def api_press(world_id: str, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    if press.ensure_reporters(db, world):
        db.commit()
    return press.view(db, world, fed)


@router.post("/worlds/{world_id}/press/conferences/{conference_id}/answers")
def api_answer_press(world_id: str, conference_id: str, body: AnswersRequest,
                     current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: press.answer(db, world, fed, conference_id, body.answers))


@router.post("/worlds/{world_id}/press/leaks")
def api_leak(world_id: str, body: LeakRequest, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: press.leak(db, world, fed, body.reporter_id))
