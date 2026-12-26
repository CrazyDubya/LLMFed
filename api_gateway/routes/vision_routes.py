"""The creative plan (booking vision): the promoter's view and edits, and rivals' public identity."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.route_guards import require_owned_federation_dep
from api_gateway.security import TokenData, get_current_user
from game_service import creative_plan_service
from game_service.world_service import get_federation
from models.game_models import GameFederationDB

router = APIRouter(prefix="/game", tags=["game-creative-plan"])


class VisionUpdate(BaseModel):
    identity: Optional[str] = None
    long_term_goal: Optional[str] = None
    tiers: Optional[Dict[str, str]] = None
    trajectories: Optional[Dict[str, Optional[Dict[str, Any]]]] = None
    title_pipelines: Optional[Dict[str, Dict[str, Any]]] = None
    planned_storylines: Optional[List[Dict[str, Any]]] = None


def _plan(db: Session, federation) -> Dict[str, Any]:
    today = creative_plan_service.current_date(db, federation.world_id)
    vision = creative_plan_service.get_vision(db, federation.id)
    if vision is None:
        if federation.is_npc:
            raise HTTPException(status_code=404, detail="This federation has no creative plan")
        creative_plan_service.sync_player_vision(db, federation, today)
        vision = creative_plan_service.get_vision(db, federation.id)
    return creative_plan_service.serialize(db, federation, vision, today)


@router.get("/federations/{federation_id}/vision")
def api_get_vision(
    federation: GameFederationDB = Depends(require_owned_federation_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The federation's creative plan. Its promoter only."""
    if not federation.is_npc:
        creative_plan_service.sync_player_vision(
            db, federation, creative_plan_service.current_date(db, federation.world_id))
    plan = _plan(db, federation)
    db.commit()
    return plan


@router.put("/federations/{federation_id}/vision")
def api_update_vision(
    data: VisionUpdate,
    federation: GameFederationDB = Depends(require_owned_federation_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Edit sections of the plan. Moving a wrestler between tiers changes how cards are scored."""
    today = creative_plan_service.current_date(db, federation.world_id)
    vision = creative_plan_service.get_vision(db, federation.id)
    if vision is None:
        _plan(db, federation)
        vision = creative_plan_service.get_vision(db, federation.id)
    try:
        creative_plan_service.update_vision(
            db, federation, vision, data.model_dump(exclude_unset=True), today)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(e))
    plan = creative_plan_service.serialize(db, federation, vision, today)
    db.commit()
    return plan


@router.post("/federations/{federation_id}/vision/regenerate")
def api_regenerate_vision(
    federation: GameFederationDB = Depends(require_owned_federation_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Throw away the plan and draft a new suggestion from the current roster."""
    today = creative_plan_service.current_date(db, federation.world_id)
    vision = creative_plan_service.draft_vision(db, federation, today, reason="Plan redrafted by the promoter")
    plan = creative_plan_service.serialize(db, federation, vision, today)
    db.commit()
    return plan


@router.get("/federations/{federation_id}/identity")
def api_federation_identity(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """A federation's public identity and long-term goal, for anyone playing in its world."""
    try:
        federation = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, federation.world_id)
    return creative_plan_service.public_identity(db, federation)
