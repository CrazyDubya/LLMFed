"""Wrestler routes: wrestler details, wrestler stats, wrestler stable/manager info."""

import logging
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from agent_service.database import get_db
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    WrestlerResponse, WrestlerStatsResponse, WrestlerDetailResponse,
)
from models.game_models import (
    ContractDB, ChampionshipDB, StorylineDB, StorylineParticipantDB, LIVE_STORYLINE_STATUSES,
    GameWrestlerDB, PlayerDB, WrestlerGoalDB,
)
from game_service.world_service import (
    get_world_wrestlers, get_wrestler_with_stats,
)
from game_service import intent_service, manager_service, memory_prompt, memory_service, stable_service
from models.memory_models import MEMORY_TIER_MONTH, MEMORY_TIER_YEAR
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-wrestler"])


class WrestlerGoalResponse(BaseModel):
    id: int
    goal_type: str
    progress: int

    model_config = ConfigDict(from_attributes=True)


# ---------------------------------------------------------------------------
# Wrestler endpoints
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/wrestlers", response_model=List[WrestlerResponse])
async def api_list_wrestlers(
    world_id: str,
    limit: int = 100,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List wrestlers in a world."""
    wrestlers = await get_world_wrestlers(db, world_id, limit=limit)
    return [WrestlerResponse.model_validate(w) for w in wrestlers]


@router.get("/wrestlers/{wrestler_id}", response_model=WrestlerDetailResponse)
async def api_get_wrestler(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get wrestler details with stats."""
    try:
        wrestler, stats = await get_wrestler_with_stats(db, wrestler_id)
        # Get current federation
        contract = (await db.scalars(select(ContractDB).where(ContractDB.wrestler_id == wrestler_id, ContractDB.status == "active"))).first()

        # Get championships
        champs = list((await db.scalars(select(ChampionshipDB).where(ChampionshipDB.current_holder_id == wrestler_id))).all())

        # Get active storylines
        storyline_parts = list((await db.scalars(select(StorylineParticipantDB).join(StorylineParticipantDB.storyline).where(StorylineParticipantDB.wrestler_id == wrestler_id, StorylineParticipantDB.left_date == None, StorylineDB.status.in_(LIVE_STORYLINE_STATUSES)))).all())

        # Compute win/loss record
        from core_engine.match_aftermath import compute_win_loss
        win_loss = await compute_win_loss(db, wrestler_id)

        return WrestlerDetailResponse(
            wrestler=WrestlerResponse.model_validate(wrestler),
            stats=WrestlerStatsResponse.model_validate(stats) if stats else None,
            current_federation=contract.federation_id if contract else None,
            current_championships=[c.name for c in champs],
            active_storylines=[sp.storyline_id for sp in storyline_parts],
            win_loss=win_loss,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/wrestlers/{wrestler_id}/goals", response_model=list[WrestlerGoalResponse])
async def api_get_wrestler_goals(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the saved progress of the signed-in player's active career goals."""
    player = (await db.scalars(select(PlayerDB).join(PlayerDB.wrestler).where(GameWrestlerDB.id == wrestler_id, GameWrestlerDB.world_id == PlayerDB.world_id, PlayerDB.user_id == current_user.user_id, PlayerDB.player_type == "wrestler", PlayerDB.is_active))).first()
    if player is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")

    return list((await db.scalars(select(WrestlerGoalDB).where(WrestlerGoalDB.wrestler_id == wrestler_id, WrestlerGoalDB.status == "active").order_by(WrestlerGoalDB.id))).all())


@router.get("/wrestlers/{wrestler_id}/career")
async def api_get_wrestler_career(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Career so far: all-time record, each remembered year and the last 12 months.

    For that wrestler's player, their promoter, or an admin: these are the
    wrestler's own memories.
    """
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    player = (await db.scalars(select(PlayerDB).where(PlayerDB.user_id == current_user.user_id, PlayerDB.world_id == wrestler.world_id))).first()
    allowed = current_user.role == "admin" or (player is not None and player.wrestler_id == wrestler_id)
    if not allowed and player is not None and player.federation_id:
        allowed = await intent_service.active_federation_id(db, wrestler.world_id, wrestler_id) == player.federation_id
    if not allowed:
        raise HTTPException(status_code=403, detail="You can only see your own wrestler's career")

    years = await memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_YEAR)
    months = await memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_MONTH, limit=12)
    return {
        "wrestler_id": wrestler_id,
        "name": wrestler.name,
        "record": await memory_prompt.career_record(db, wrestler_id),
        "years": [memory_service.serialize(m) for m in years],
        "months": [memory_service.serialize(m) for m in months],
    }


@router.get("/wrestlers/{wrestler_id}/manager")
async def api_get_wrestler_manager(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get a wrestler's active manager."""
    result = await manager_service.get_wrestler_manager(db, wrestler_id)
    if not result:
        return {"has_manager": False}
    bond = result["bond"]
    return {
        "has_manager": True,
        "manager_id": bond.manager_id,
        "manager_name": result["manager_name"],
        "role": bond.role,
        "effectiveness": bond.effectiveness,
        "specialization": bond.specialization,
        "charisma_bonus": bond.charisma_bonus,
        "heat_bonus": bond.heat_bonus,
    }


@router.get("/wrestlers/{wrestler_id}/stable")
async def api_get_wrestler_stable(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the stable a wrestler belongs to, if any."""
    result = await stable_service.get_wrestler_stable(db, wrestler_id)
    if not result:
        return {"in_stable": False}
    stable = result["stable"]
    member = result["member"]
    return {
        "in_stable": True,
        "stable_id": stable.id,
        "stable_name": stable.name,
        "role": member.role,
        "loyalty": member.loyalty,
        "influence": member.influence,
    }
