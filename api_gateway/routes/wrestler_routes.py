"""Wrestler routes: wrestler details, wrestler stats, wrestler stable/manager info."""

import logging
from typing import List
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import get_current_user, TokenData
from models.defaults import unless_none
from models.game_schemas import (
    WrestlerResponse, WrestlerStatsResponse, WrestlerDetailResponse,
    CareerHubFederation, CareerHubContract, CareerHubChampionship,
    CareerHubRival, CareerHubStoryline, CareerHubShow, CareerHubPromoEvent,
    CareerHubResponse,
)
from models.game_models import (
    ContractDB, ChampionshipDB, StorylineDB, StorylineParticipantDB, LIVE_STORYLINE_STATUSES,
    GameWrestlerDB, PlayerDB, WrestlerGoalDB, WorldDB, GameFederationDB,
    ShowDB, ShowSegmentDB, MatchDB, MatchParticipantDB, GameNarrativeLogDB,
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
        # Get current federation
        contract = db.query(ContractDB).filter(
            ContractDB.wrestler_id == wrestler_id,
            ContractDB.status == "active",
        ).first()

        # Get championships
        from sqlalchemy import or_
        champs = db.query(ChampionshipDB).filter(
            or_(
                ChampionshipDB.current_holder_id == wrestler_id,
                ChampionshipDB.current_holder2_id == wrestler_id,
            ),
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
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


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


@router.get("/worlds/{world_id}/wrestlers/{wrestler_id}/hub", response_model=CareerHubResponse)
def api_get_wrestler_hub(
    world_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Unified Career Hub dossier, schedule, and promo feed for the owning wrestler player."""
    player = db.query(PlayerDB).join(PlayerDB.wrestler).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
        PlayerDB.world_id == world_id,
        PlayerDB.user_id == current_user.user_id,
        PlayerDB.player_type == "wrestler",
        PlayerDB.is_active,
    ).first()
    if player is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")

    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")

    # Active contract and federation
    contract = db.query(ContractDB).filter(
        ContractDB.world_id == world_id,
        ContractDB.wrestler_id == wrestler_id,
        ContractDB.status == "active",
    ).first()
    federation_dto = None
    contract_dto = None
    if contract is not None:
        fed = db.get(GameFederationDB, contract.federation_id)
        if fed is not None:
            federation_dto = CareerHubFederation(
                id=fed.id,
                name=fed.name,
                short_name=fed.short_name,
                prestige=unless_none(fed.prestige, 50),
            )
        contract_dto = CareerHubContract(
            id=contract.id,
            status=contract.status,
            salary_weekly=contract.salary_weekly or 0.0,
            start_date=contract.start_date,
            end_date=contract.end_date,
            is_exclusive=bool(contract.is_exclusive),
        )

    # Held championships
    champs = db.query(ChampionshipDB).filter(
        ChampionshipDB.world_id == world_id,
        ChampionshipDB.current_holder_id == wrestler_id,
    ).order_by(ChampionshipDB.prestige.desc(), ChampionshipDB.name.asc()).all()
    championship_dtos = [
        CareerHubChampionship(
            id=c.id,
            name=c.name,
            prestige=unless_none(c.prestige, 50),
            defenses=c.defenses or 0,
        )
        for c in champs
    ]

    # Win-loss record
    from core_engine.match_aftermath import compute_win_loss
    win_loss = compute_win_loss(db, wrestler_id)

    # Active storylines with rival names and heat
    storylines = db.query(StorylineDB).join(
        StorylineParticipantDB, StorylineParticipantDB.storyline_id == StorylineDB.id,
    ).filter(
        StorylineDB.world_id == world_id,
        StorylineParticipantDB.wrestler_id == wrestler_id,
        StorylineParticipantDB.left_date.is_(None),
        StorylineDB.status.in_(LIVE_STORYLINE_STATUSES),
    ).order_by(StorylineDB.heat.desc(), StorylineDB.id.asc()).all()

    storyline_ids = [s.id for s in storylines]
    rivals_by_storyline: dict[str, list[CareerHubRival]] = {sid: [] for sid in storyline_ids}
    if storyline_ids:
        other_rows = db.query(
            StorylineParticipantDB.storyline_id,
            GameWrestlerDB.id,
            GameWrestlerDB.name,
        ).join(
            GameWrestlerDB, GameWrestlerDB.id == StorylineParticipantDB.wrestler_id,
        ).filter(
            StorylineParticipantDB.storyline_id.in_(storyline_ids),
            StorylineParticipantDB.left_date.is_(None),
            StorylineParticipantDB.wrestler_id != wrestler_id,
        ).order_by(GameWrestlerDB.name.asc()).all()
        for sid, wid, wname in other_rows:
            rivals_by_storyline[sid].append(CareerHubRival(id=wid, name=wname))

    storyline_dtos = [
        CareerHubStoryline(
            id=s.id,
            name=s.name,
            storyline_type=s.storyline_type or "feud",
            status=s.status or "active",
            heat=s.heat or 0,
            rivals=rivals_by_storyline.get(s.id, []),
        )
        for s in storylines
    ]

    # Next 5 upcoming federation shows with booking flags
    upcoming_show_dtos: list[CareerHubShow] = []
    if contract is not None:
        shows = db.query(ShowDB).filter(
            ShowDB.world_id == world_id,
            ShowDB.federation_id == contract.federation_id,
            ~ShowDB.is_completed,
            ~ShowDB.is_canceled,
            ShowDB.game_date >= world.current_game_date,
        ).order_by(ShowDB.game_date.asc(), ShowDB.id.asc()).limit(5).all()

        show_ids = [sh.id for sh in shows]
        booked_match_by_show: dict[str, str] = {}
        opponents_by_match: dict[str, list[str]] = {}
        if show_ids:
            booked_rows = db.query(
                ShowSegmentDB.show_id,
                MatchDB.id,
            ).join(
                MatchDB, MatchDB.id == ShowSegmentDB.match_id,
            ).join(
                MatchParticipantDB, MatchParticipantDB.match_id == MatchDB.id,
            ).filter(
                ShowSegmentDB.show_id.in_(show_ids),
                MatchParticipantDB.wrestler_id == wrestler_id,
                MatchParticipantDB.role == "competitor",
                ~MatchDB.is_completed,
            ).order_by(ShowSegmentDB.position.asc()).all()
            for show_id, match_id in booked_rows:
                booked_match_by_show.setdefault(show_id, match_id)

            booked_match_ids = list(set(booked_match_by_show.values()))
            if booked_match_ids:
                opp_rows = db.query(
                    MatchParticipantDB.match_id,
                    GameWrestlerDB.name,
                ).join(
                    GameWrestlerDB, GameWrestlerDB.id == MatchParticipantDB.wrestler_id,
                ).filter(
                    MatchParticipantDB.match_id.in_(booked_match_ids),
                    MatchParticipantDB.role == "competitor",
                    MatchParticipantDB.wrestler_id != wrestler_id,
                ).order_by(GameWrestlerDB.name.asc()).all()
                for mid, opp_name in opp_rows:
                    opponents_by_match.setdefault(mid, []).append(opp_name)

        for sh in shows:
            mid = booked_match_by_show.get(sh.id)
            upcoming_show_dtos.append(CareerHubShow(
                id=sh.id,
                name=sh.name,
                show_type=sh.show_type or "weekly",
                game_date=sh.game_date,
                venue=sh.venue,
                is_booked=mid is not None,
                match_id=mid,
                opponents=opponents_by_match.get(mid, []) if mid else [],
            ))

    # Recent promo narrative events involving this wrestler
    promo_logs = db.query(GameNarrativeLogDB).filter(
        GameNarrativeLogDB.world_id == world_id,
        GameNarrativeLogDB.event_type == "promo",
    ).order_by(GameNarrativeLogDB.id.desc()).limit(100).all()
    recent_promo_dtos: list[CareerHubPromoEvent] = []
    for log in promo_logs:
        entities = log.involved_entities or []
        if wrestler_id in entities:
            recent_promo_dtos.append(CareerHubPromoEvent(
                id=log.id,
                game_date=log.game_date,
                description=log.description,
            ))
            if len(recent_promo_dtos) >= 5:
                break

    return CareerHubResponse(
        wrestler_id=wrestler_id,
        federation=federation_dto,
        contract=contract_dto,
        championships=championship_dtos,
        win_loss=win_loss,
        active_storylines=storyline_dtos,
        upcoming_shows=upcoming_show_dtos,
        recent_promos=recent_promo_dtos,
    )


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
