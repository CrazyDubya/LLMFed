"""Kayfabe press: the writers covering a promoter, their scoops, press conferences and leaks."""

from typing import Any, Dict, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_promoter_world_dep
from api_gateway.routes._common import run_route_action
from game_service import press_service as press
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-press"])


class AnswersRequest(BaseModel):
    answers: Dict[str, str] = Field(default_factory=dict, max_length=10)


class LeakRequest(BaseModel):
    reporter_id: str = Field(min_length=1, max_length=64)


@router.get("/worlds/{world_id}/press")
def api_press(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    if press.ensure_reporters(db, world):
        db.commit()
    return press.view(db, world, fed)


@router.post("/worlds/{world_id}/press/conferences/{conference_id}/answers")
def api_answer_press(conference_id: str, body: AnswersRequest,
                     world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed

    def _action():
        press.ensure_reporters(db, world)
        press.answer(db, world, fed, conference_id, body.answers)

    return run_route_action(db, _action, view=lambda: press.view(db, world, fed), rollback_after_view=True)


@router.post("/worlds/{world_id}/press/leaks")
def api_leak(body: LeakRequest, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed

    def _action():
        press.ensure_reporters(db, world)
        press.leak(db, world, fed, body.reporter_id)

    return run_route_action(db, _action, view=lambda: press.view(db, world, fed), rollback_after_view=True)
