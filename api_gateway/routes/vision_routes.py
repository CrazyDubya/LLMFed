from sqlalchemy.ext.asyncio import AsyncSession
"""The creative plan (booking vision): the promoter's view and edits, and rivals' public identity."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import creative_plan_service
from game_service.world_service import get_federation

router = APIRouter(prefix="/game", tags=["game-creative-plan"])


class VisionUpdate(BaseModel):
    identity: Optional[str] = None
    long_term_goal: Optional[str] = None
    tiers: Optional[Dict[str, str]] = None
    trajectories: Optional[Dict[str, Optional[Dict[str, Any]]]] = None
    title_pipelines: Optional[Dict[str, Dict[str, Any]]] = None
    planned_storylines: Optional[List[Dict[str, Any]]] = None


async def _owned_federation(db: AsyncSession, user: TokenData, federation_id: str):
    try:
        federation = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, user, federation.world_id, federation_id)
    return federation


async def _plan(db: AsyncSession, federation) -> Dict[str, Any]:
    today = await creative_plan_service.current_date(db, federation.world_id)
    vision = await creative_plan_service.get_vision(db, federation.id)
    if vision is None:
        if federation.is_npc:
            raise HTTPException(status_code=404, detail="This federation has no creative plan")
        await creative_plan_service.sync_player_vision(db, federation, today)
        vision = await creative_plan_service.get_vision(db, federation.id)
    return await creative_plan_service.serialize(db, federation, vision, today)


@router.get("/federations/{federation_id}/vision")
async def api_get_vision(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The federation's creative plan. Its promoter only."""
    federation = await _owned_federation(db, current_user, federation_id)
    if not federation.is_npc:
        await creative_plan_service.sync_player_vision(
            db, federation, await creative_plan_service.current_date(db, federation.world_id))
    plan = await _plan(db, federation)
    await db.commit()
    return plan


@router.put("/federations/{federation_id}/vision")
async def api_update_vision(
    federation_id: str,
    data: VisionUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Edit sections of the plan. Moving a wrestler between tiers changes how cards are scored."""
    federation = await _owned_federation(db, current_user, federation_id)
    today = await creative_plan_service.current_date(db, federation.world_id)
    vision = await creative_plan_service.get_vision(db, federation.id)
    if vision is None:
        await _plan(db, federation)
        vision = await creative_plan_service.get_vision(db, federation.id)
    try:
        await creative_plan_service.update_vision(
            db, federation, vision, data.model_dump(exclude_unset=True), today)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(e))
    plan = await creative_plan_service.serialize(db, federation, vision, today)
    await db.commit()
    return plan


@router.post("/federations/{federation_id}/vision/regenerate")
async def api_regenerate_vision(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Throw away the plan and draft a new suggestion from the current roster."""
    federation = await _owned_federation(db, current_user, federation_id)
    today = await creative_plan_service.current_date(db, federation.world_id)
    vision = await creative_plan_service.draft_vision(db, federation, today, reason="Plan redrafted by the promoter")
    plan = await creative_plan_service.serialize(db, federation, vision, today)
    await db.commit()
    return plan


@router.get("/federations/{federation_id}/identity")
async def api_federation_identity(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """A federation's public identity and long-term goal, for anyone playing in its world."""
    try:
        federation = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, current_user, federation.world_id)
    return await creative_plan_service.public_identity(db, federation)
