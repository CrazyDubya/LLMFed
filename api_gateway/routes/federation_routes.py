"""Federation routes: federation details, roster, free agents, shows list, championships."""

import logging
from typing import List, Literal
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import case
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    FederationAudienceResponse,
    FederationResponse,
    WrestlerResponse,
    ShowResponse,
    ChampionshipResponse,
    ChampionshipReignResponse,
)
from models.game_models import (
    ShowDB, ChampionshipDB, ChampionshipHistoryDB, GameWrestlerDB, WorldDB, GameFederationDB,
)
from game_service.fan_service import fan_base_from_json
from game_service.world_service import (
    get_federation, get_roster, get_free_agents, get_world_federations,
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


@router.get(
    "/worlds/{world_id}/federations/{federation_id}/audience",
    response_model=FederationAudienceResponse,
)
def api_get_federation_audience(
    world_id: str,
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get current audience estimates and changes recorded by completed shows."""
    fed = db.query(GameFederationDB.fan_base_snapshot).filter(
        GameFederationDB.id == federation_id,
        GameFederationDB.world_id == world_id,
    ).one_or_none()
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found in this world")

    snapshot = fed.fan_base_snapshot
    current = fan_base_from_json(snapshot).to_dict() if snapshot and snapshot.get("segments") else None
    shows = db.query(ShowDB.id, ShowDB.name, ShowDB.game_date, ShowDB.audience_impact).filter(
        ShowDB.world_id == world_id,
        ShowDB.federation_id == federation_id,
        ShowDB.is_completed.is_(True),
        ShowDB.is_canceled.is_(False),
    ).order_by(ShowDB.game_date.desc(), ShowDB.created_at.desc(), ShowDB.id.desc()).all()
    return {"current": current, "shows": shows}


@router.get("/worlds/{world_id}/free-agents", response_model=List[WrestlerResponse])
def api_list_free_agents(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List free agent wrestlers in a world."""
    wrestlers = get_free_agents(db, world_id)
    return [WrestlerResponse.model_validate(w) for w in wrestlers]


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


@router.get("/championships/{championship_id}/history", response_model=List[ChampionshipReignResponse])
def api_championship_history(
    championship_id: str,
    limit: int = Query(20, ge=1, le=100),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List a championship's reigns, newest first."""
    if not db.query(ChampionshipDB.id).filter(ChampionshipDB.id == championship_id).first():
        raise HTTPException(status_code=404, detail="Championship not found")
    rows = (
        db.query(ChampionshipHistoryDB, GameWrestlerDB.name)
        .outerjoin(GameWrestlerDB, GameWrestlerDB.id == ChampionshipHistoryDB.wrestler_id)
        .filter(ChampionshipHistoryDB.championship_id == championship_id)
        .order_by(ChampionshipHistoryDB.reign_start.desc(), ChampionshipHistoryDB.id.desc())
        .limit(limit)
        .all()
    )
    return [
        ChampionshipReignResponse(
            id=reign.id,
            wrestler_id=reign.wrestler_id,
            wrestler_name=name,
            reign_start=reign.reign_start,
            reign_end=reign.reign_end,
            defenses=reign.defenses or 0,
            how_won=reign.how_won,
            how_lost=reign.how_lost,
        )
        for reign, name in rows
    ]
