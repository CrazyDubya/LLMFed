"""Rival promoters: the people behind the AI promotions, talks with them, and invasions."""

from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_promoter_world_dep
from api_gateway.routes._common import run_route_action
from game_service import llm_policy
from game_service import rival_service as rivals
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-rivals"])


class TalkRequest(BaseModel):
    approach: str = Field(min_length=1, max_length=20)
    words: Optional[str] = Field(default=None, max_length=3000)


class InvasionRequest(BaseModel):
    show_id: str = Field(min_length=1, max_length=64)
    wrestler_ids: List[str] = Field(default_factory=list, max_length=10)


class ResponseRequest(BaseModel):
    response: str = Field(min_length=1, max_length=20)


@router.get("/worlds/{world_id}/rivals")
def api_rivals(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    if rivals.ensure_rivals(db, world):
        db.commit()
    return rivals.view(db, world, fed)


@router.post("/worlds/{world_id}/rivals/{rival_id}/talks")
def api_rival_talk(rival_id: str, body: TalkRequest,
                   world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed

    def _action():
        with llm_policy.world_scope(db, world):
            rivals.ensure_rivals(db, world)
            rivals.talk(db, world, fed, rival_id, body.approach, body.words)

    return run_route_action(
        db, _action, view=lambda: rivals.view(db, world, fed),
        lock_world_id=world.id, rollback_after_view=True,
    )


@router.post("/worlds/{world_id}/rivals/invasions")
def api_plan_invasion(body: InvasionRequest,
                      world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed

    def _action():
        with llm_policy.world_scope(db, world):
            rivals.ensure_rivals(db, world)
            rivals.plan_invasion(db, world, fed, body.show_id, body.wrestler_ids)

    return run_route_action(
        db, _action, view=lambda: rivals.view(db, world, fed),
        lock_world_id=world.id, rollback_after_view=True,
    )


@router.post("/worlds/{world_id}/rivals/invasions/{invasion_id}/call-off")
def api_call_off_invasion(invasion_id: str,
                          world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                          db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed

    def _action():
        with llm_policy.world_scope(db, world):
            rivals.ensure_rivals(db, world)
            rivals.call_off(db, world, fed, invasion_id)

    return run_route_action(
        db, _action, view=lambda: rivals.view(db, world, fed),
        lock_world_id=world.id, rollback_after_view=True,
    )


@router.post("/worlds/{world_id}/rivals/invasions/{invasion_id}/response")
def api_answer_invasion(invasion_id: str, body: ResponseRequest,
                        world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                        db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed

    def _action():
        with llm_policy.world_scope(db, world):
            rivals.ensure_rivals(db, world)
            rivals.respond(db, world, fed, invasion_id, body.response)

    return run_route_action(
        db, _action, view=lambda: rivals.view(db, world, fed),
        lock_world_id=world.id, rollback_after_view=True,
    )
