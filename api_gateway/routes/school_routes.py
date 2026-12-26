"""Developmental: a promoter's wrestling school, scouting trips and call-ups."""

from typing import Any, Dict, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.route_guards import require_promoter_world_dep
from api_gateway.routes._common import run_route_action
from game_service import school_service as school
from game_service.live_show_service import narrative_logger
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-school"])


class ScoutRequest(BaseModel):
    region: str = Field(min_length=1, max_length=20)
    depth: str = Field(min_length=1, max_length=10)


class CoachRequest(BaseModel):
    wrestler_id: Optional[str] = Field(default=None, max_length=64)


@router.get("/worlds/{world_id}/school")
def api_school(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return school.view(db, world, fed)


@router.post("/worlds/{world_id}/school")
def api_open_school(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: school.open_school(db, world, fed, narrative_logger(db, world)),
        view=lambda: school.view(db, world, fed),
        rollback_after_view=True,
    )


@router.put("/worlds/{world_id}/school/level")
def api_upgrade_school(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: school.upgrade(db, world, fed),
        view=lambda: school.view(db, world, fed),
        rollback_after_view=True,
    )


@router.put("/worlds/{world_id}/school/coach")
def api_school_coach(body: CoachRequest, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: school.set_coach(db, world, fed, body.wrestler_id),
        view=lambda: school.view(db, world, fed),
        rollback_after_view=True,
    )


@router.post("/worlds/{world_id}/school/scouting")
def api_scout(body: ScoutRequest, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: school.scout(db, world, fed, body.region, body.depth),
        view=lambda: school.view(db, world, fed),
        rollback_after_view=True,
    )


@router.post("/worlds/{world_id}/school/trainees/{trainee_id}/enroll")
def api_enroll(trainee_id: str, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: school.enroll(db, world, fed, trainee_id, narrative_logger(db, world)),
        view=lambda: school.view(db, world, fed),
        rollback_after_view=True,
    )


@router.post("/worlds/{world_id}/school/trainees/{trainee_id}/call-up")
def api_call_up(trainee_id: str, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: school.call_up(db, world, fed, trainee_id, narrative_logger(db, world)),
        view=lambda: school.view(db, world, fed),
        rollback_after_view=True,
    )


@router.delete("/worlds/{world_id}/school/trainees/{trainee_id}")
def api_release(trainee_id: str, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: school.release(db, world, fed, trainee_id),
        view=lambda: school.view(db, world, fed),
        rollback_after_view=True,
    )
