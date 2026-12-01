"""Federation routes: federation details, roster, free agents, shows list, championships."""

import logging
from typing import List, Literal
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    FederationResponse,
    WrestlerResponse,
    ShowResponse,
    ChampionshipResponse,
    TalentMarketResponse,
    TalentOfferCreate,
    TalentOfferResponse,
)
from models.game_models import (
    ShowDB, ChampionshipDB, WorldDB,
)
from game_service.inter_federation_service import create_promoter_offer, get_talent_market
from game_service.world_service import (
    get_federation, get_roster, get_free_agents, get_world, get_world_federations,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-federation"])


# ---------------------------------------------------------------------------
# Federation endpoints
# ---------------------------------------------------------------------------

@router.get("/worlds/{world_id}/federations", response_model=List[FederationResponse])
def api_list_federations(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List all federations in a world."""
    feds = get_world_federations(db, world_id)
    return [FederationResponse.model_validate(f) for f in feds]


@router.get("/federations/{federation_id}", response_model=FederationResponse)
def api_get_federation(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get federation details."""
    try:
        fed = get_federation(db, federation_id)
        return FederationResponse.model_validate(fed)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/federations/{federation_id}/roster", response_model=List[WrestlerResponse])
def api_get_roster(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get a federation's roster."""
    wrestlers = get_roster(db, federation_id)
    return [WrestlerResponse.model_validate(w) for w in wrestlers]


@router.get("/worlds/{world_id}/free-agents", response_model=List[WrestlerResponse])
def api_list_free_agents(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List free agent wrestlers in a world."""
    wrestlers = get_free_agents(db, world_id)
    return [WrestlerResponse.model_validate(w) for w in wrestlers]


@router.get("/worlds/{world_id}/federations/{federation_id}/talent-offers", response_model=TalentMarketResponse)
def api_get_talent_market(
    world_id: str,
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    require_world_write_access(db, current_user, world_id, federation_id)
    return get_talent_market(db, get_world(db, world_id), federation_id)


@router.post(
    "/worlds/{world_id}/federations/{federation_id}/talent-offers",
    response_model=TalentOfferResponse, status_code=201,
)
def api_create_talent_offer(
    world_id: str,
    federation_id: str,
    terms: TalentOfferCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    require_world_write_access(db, current_user, world_id, federation_id)
    try:
        offer = create_promoter_offer(db, get_world(db, world_id), federation_id, terms)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return offer


# ---------------------------------------------------------------------------
# Federation shows listing
# ---------------------------------------------------------------------------

@router.get("/federations/{federation_id}/shows", response_model=List[ShowResponse])
def api_list_shows(
    federation_id: str,
    limit: int = 20,
    order: Literal["newest", "booking"] = "newest",
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List federation shows. Booking order puts upcoming, unfinished shows first, soonest first."""
    query = db.query(ShowDB).filter(ShowDB.federation_id == federation_id)
    if order == "booking":
        query = query.join(WorldDB, WorldDB.id == ShowDB.world_id)
        bookable = (
            ShowDB.is_completed.is_(False)
            & ShowDB.is_canceled.is_(False)
            & (ShowDB.game_date >= WorldDB.current_game_date)
        )
        query = query.order_by(
            case((bookable, 0), else_=1),
            case((bookable, ShowDB.game_date)).asc(),
            ShowDB.game_date.desc(),
            ShowDB.created_at.desc(),
            ShowDB.id.desc(),
        )
    else:
        query = query.order_by(ShowDB.game_date.desc())
    shows = query.limit(limit).all()
    return [ShowResponse.model_validate(s) for s in shows]


# ---------------------------------------------------------------------------
# Championships
# ---------------------------------------------------------------------------

@router.get("/federations/{federation_id}/championships", response_model=List[ChampionshipResponse])
def api_list_championships(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List championships for a federation."""
    champs = db.query(ChampionshipDB).filter(
        ChampionshipDB.federation_id == federation_id,
        ChampionshipDB.is_active,
    ).all()
    return [ChampionshipResponse.model_validate(c) for c in champs]
