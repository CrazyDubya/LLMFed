"""Wrestler routes: wrestler details, wrestler stats, wrestler stable/manager info."""

import logging
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access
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
def api_list_wrestlers(
    world_id: str,
    limit: int = 100,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List wrestlers in a world."""
    require_world_read_access(db, current_user, world_id, allow_spectator=True)
    wrestlers = get_world_wrestlers(db, world_id, limit=limit)
    return [WrestlerResponse.model_validate(w) for w in wrestlers]


@router.get("/wrestlers/{wrestler_id}", response_model=WrestlerDetailResponse)
def api_get_wrestler(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get wrestler details with stats."""
    try:
        wrestler, stats = get_wrestler_with_stats(db, wrestler_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_read_access(db, current_user, wrestler.world_id, allow_spectator=True)
    # Get current federation
    contract = db.query(ContractDB).filter(
        ContractDB.wrestler_id == wrestler_id,
        ContractDB.status == "active",
    ).first()

    # Get championships
    champs = db.query(ChampionshipDB).filter(
        ChampionshipDB.current_holder_id == wrestler_id,
    ).all()

    # Get active storylines
    storyline_parts = db.query(StorylineParticipantDB).join(StorylineParticipantDB.storyline).filter(
        StorylineParticipantDB.wrestler_id == wrestler_id,
        StorylineParticipantDB.left_date == None,
        StorylineDB.status.in_(LIVE_STORYLINE_STATUSES),
    ).all()

    # Compute win/loss record
    from core_engine.match_aftermath import compute_win_loss
    win_loss = compute_win_loss(db, wrestler_id)

    return WrestlerDetailResponse(
        wrestler=WrestlerResponse.model_validate(wrestler),
        stats=WrestlerStatsResponse.model_validate(stats) if stats else None,
        current_federation=contract.federation_id if contract else None,
        current_championships=[c.name for c in champs],
        active_storylines=[sp.storyline_id for sp in storyline_parts],
        win_loss=win_loss,
    )


@router.get("/wrestlers/{wrestler_id}/goals", response_model=list[WrestlerGoalResponse])
def api_get_wrestler_goals(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get the saved progress of the signed-in player's active career goals."""
    player = db.query(PlayerDB).join(PlayerDB.wrestler).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == PlayerDB.world_id,
        PlayerDB.user_id == current_user.user_id,
        PlayerDB.player_type == "wrestler",
        PlayerDB.is_active,
    ).first()
    if player is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")

    return db.query(WrestlerGoalDB).filter(
        WrestlerGoalDB.wrestler_id == wrestler_id,
        WrestlerGoalDB.status == "active",
    ).order_by(WrestlerGoalDB.id).all()


@router.get("/wrestlers/{wrestler_id}/career")
def api_get_wrestler_career(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Career so far: all-time record, each remembered year and the last 12 months.

    For that wrestler's player, their promoter, or an admin: these are the
    wrestler's own memories.
    """
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    player = db.query(PlayerDB).filter(
        PlayerDB.user_id == current_user.user_id, PlayerDB.world_id == wrestler.world_id,
    ).first()
    allowed = current_user.role == "admin" or (player is not None and player.wrestler_id == wrestler_id)
    if not allowed and player is not None and player.federation_id:
        allowed = intent_service.active_federation_id(db, wrestler.world_id, wrestler_id) == player.federation_id
    if not allowed:
        raise HTTPException(status_code=403, detail="You can only see your own wrestler's career")

    years = memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_YEAR)
    months = memory_service.memories_for(db, wrestler_id, tier=MEMORY_TIER_MONTH, limit=12)
    return {
        "wrestler_id": wrestler_id,
        "name": wrestler.name,
        "record": memory_prompt.career_record(db, wrestler_id),
        "years": [memory_service.serialize(m) for m in years],
        "months": [memory_service.serialize(m) for m in months],
    }


@router.get("/wrestlers/{wrestler_id}/manager")
def api_get_wrestler_manager(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get a wrestler's active manager."""
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    require_world_read_access(db, current_user, wrestler.world_id, allow_spectator=True)
    result = manager_service.get_wrestler_manager(db, wrestler_id)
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
def api_get_wrestler_stable(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get the stable a wrestler belongs to, if any."""
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    require_world_read_access(db, current_user, wrestler.world_id, allow_spectator=True)
    result = stable_service.get_wrestler_stable(db, wrestler_id)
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
