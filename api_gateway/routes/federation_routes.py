"""Federation routes: federation details, roster, free agents, shows list, championships."""

import logging
from typing import Any, Dict, List, Literal
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import and_, case, or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import (
    can_read_federation, readable_federations, require_federation_read_access,
    require_world_read_access, require_world_write_access,
)
from api_gateway.security import get_current_user, TokenData
from api_gateway.show_views import show_view
from models.game_schemas import (
    AudienceCurrent,
    FederationAudienceResponse,
    FederationResponse,
    FreeAgentResponse,
    WrestlerResponse,
    ShowResponse,
    ChampionshipResponse,
    ChampionshipReignResponse,
    ScoutingShortlistAdd,
    ScoutingShortlistResponse,
    TalentMarketResponse,
    TalentOfferCreate,
    TalentOfferResponse,
)
from models.game_models import (
    ShowDB, ChampionshipDB, ChampionshipHistoryDB, ContractDB, GameFederationDB, GameWrestlerDB,
    ScoutingShortlistEntryDB, WorldDB, WrestlerStatsDB,
)
from game_service import commentary_service, lookups, weights
from game_service.fan_service import fan_base_from_json
from game_service.show_service import booked_segment_counts
from game_service.inter_federation_service import create_promoter_offer, get_talent_market
from game_service import asking_price
from game_service.world_service import (
    get_federation, get_roster, get_free_agents, get_world, get_world_federations,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-federation"])


# ---------------------------------------------------------------------------
# Federation endpoints
# ---------------------------------------------------------------------------

FEDERATION_MONEY = ("budget", "weekly_revenue", "weekly_expenses", "tv_deal_value")


def _federation_view(federation: GameFederationDB, show_money: bool) -> FederationResponse:
    """A federation as anyone may watch it; its money only for players in its world."""
    view = FederationResponse.model_validate(federation)
    if not show_money:
        for field in FEDERATION_MONEY:
            setattr(view, field, None)
    return view


@router.get("/worlds/{world_id}/federations", response_model=List[FederationResponse])
def api_list_federations(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List all federations in a world. Each one's money only for those who can read it:
    its own promoter, or any player in the world for an AI-run federation."""
    require_world_read_access(db, current_user, world_id, allow_spectator=True)
    feds = get_world_federations(db, world_id)
    readable = readable_federations(db, current_user, world_id, [f.id for f in feds])
    return [_federation_view(f, f.id in readable) for f in feds]


@router.get("/federations/{federation_id}", response_model=FederationResponse)
def api_get_federation(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get federation details. Its money only for those who can read it."""
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_read_access(db, current_user, fed.world_id, allow_spectator=True)
    return _federation_view(fed, can_read_federation(db, current_user, fed.world_id, fed.id))


@router.get("/federations/{federation_id}/roster", response_model=List[WrestlerResponse])
def api_get_roster(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get a federation's roster."""
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_read_access(db, current_user, fed.world_id, allow_spectator=True)
    wrestlers = get_roster(db, federation_id)
    return [WrestlerResponse.model_validate(w) for w in wrestlers]


def _audience_current(db: Session, world_id: str, federation_id: str) -> dict | None:
    fed = db.query(GameFederationDB.fan_base_snapshot).filter(
        GameFederationDB.id == federation_id,
        GameFederationDB.world_id == world_id,
    ).one_or_none()
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found in this world")

    snapshot = fed.fan_base_snapshot
    return fan_base_from_json(snapshot).to_dict() if snapshot and snapshot.get("segments") else None


@router.get(
    "/worlds/{world_id}/federations/{federation_id}/audience/current",
    response_model=AudienceCurrent | None,
)
def api_get_federation_audience_current(
    world_id: str,
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get current audience estimates without loading show history."""
    require_federation_read_access(db, current_user, world_id, federation_id)
    return _audience_current(db, world_id, federation_id)


@router.get(
    "/worlds/{world_id}/federations/{federation_id}/audience",
    response_model=FederationAudienceResponse,
)
def api_get_federation_audience(
    world_id: str,
    federation_id: str,
    limit: int = Query(20, ge=1, le=100),
    cursor: str | None = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get current audience estimates and one page of completed shows, newest first."""
    require_federation_read_access(db, current_user, world_id, federation_id)
    current = _audience_current(db, world_id, federation_id)
    completed = db.query(ShowDB.id, ShowDB.name, ShowDB.game_date, ShowDB.audience_impact).filter(
        ShowDB.world_id == world_id,
        ShowDB.federation_id == federation_id,
        ShowDB.is_completed.is_(True),
        ShowDB.is_canceled.is_(False),
    )
    if cursor is not None:
        boundary = completed.with_entities(ShowDB.game_date, ShowDB.created_at).filter(
            ShowDB.id == cursor,
        ).one_or_none()
        if boundary is None:
            raise HTTPException(status_code=400, detail="Invalid audience history cursor")

        date, created_at = boundary
        # DESC sorts NULLs first in PostgreSQL and last in SQLite.
        nulls_first = db.get_bind().dialect.name == "postgresql"
        same_timestamp = and_(ShowDB.created_at == created_at, ShowDB.id < cursor)
        if created_at is None:
            older_on_date = or_(ShowDB.created_at.is_not(None), same_timestamp) if nulls_first else same_timestamp
        else:
            older_on_date = or_(ShowDB.created_at < created_at, same_timestamp)
            if not nulls_first:
                older_on_date = or_(older_on_date, ShowDB.created_at.is_(None))
        completed = completed.filter(or_(
            ShowDB.game_date < date,
            and_(ShowDB.game_date == date, older_on_date),
        ))

    shows = completed.order_by(ShowDB.game_date.desc(), ShowDB.created_at.desc(), ShowDB.id.desc()).limit(
        limit + 1,
    ).all()
    return {"current": current, "shows": shows[:limit], "next_cursor": shows[limit - 1].id if len(shows) > limit else None}


@router.get("/worlds/{world_id}/free-agents", response_model=List[FreeAgentResponse])
def api_list_free_agents(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List free agent wrestlers in a world, with what each wants a week."""
    require_world_read_access(db, current_user, world_id, allow_spectator=True)
    return [
        FreeAgentResponse(**WrestlerResponse.model_validate(w).model_dump(), asking_price=asking_price.of(w))
        for w in get_free_agents(db, world_id)
    ]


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
# Scouting shortlist
# ---------------------------------------------------------------------------

def _scouting_federation(db: Session, federation_id: str) -> GameFederationDB:
    try:
        return get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


def _scouting_wrestler(db: Session, wrestler_id: str, world_id: str) -> GameWrestlerDB:
    wrestler = db.query(GameWrestlerDB).filter_by(id=wrestler_id, world_id=world_id).first()
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found in this world")
    return wrestler


@router.get("/federations/{federation_id}/scouting-shortlist", response_model=list[ScoutingShortlistResponse])
def api_list_scouting_shortlist(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List a federation's prospects and their current availability. Not for rivals or outsiders."""
    federation = _scouting_federation(db, federation_id)
    require_federation_read_access(db, current_user, federation.world_id, federation.id)
    rows = (
        db.query(GameWrestlerDB.id, GameWrestlerDB.name, GameWrestlerDB.is_active, GameFederationDB.name,
                 ScoutingShortlistEntryDB.scout_level)
        .select_from(ScoutingShortlistEntryDB)
        .join(GameWrestlerDB, GameWrestlerDB.id == ScoutingShortlistEntryDB.wrestler_id)
        .outerjoin(ContractDB, and_(
            ContractDB.wrestler_id == GameWrestlerDB.id,
            ContractDB.world_id == federation.world_id,
            ContractDB.status == "active",
        ))
        .outerjoin(GameFederationDB, and_(
            GameFederationDB.id == ContractDB.federation_id,
            GameFederationDB.world_id == federation.world_id,
        ))
        .filter(
            ScoutingShortlistEntryDB.federation_id == federation_id,
            GameWrestlerDB.world_id == federation.world_id,
        )
        .order_by(ScoutingShortlistEntryDB.created_at, GameWrestlerDB.id, ContractDB.start_date.desc(), ContractDB.id)
    )
    from game_service import scouting_service
    prospects = {}
    for wrestler_id, name, is_active, signed_by, level in rows:
        if wrestler_id not in prospects:
            stats = lookups.one(db, WrestlerStatsDB, wrestler_id=wrestler_id)
            prospects[wrestler_id] = ScoutingShortlistResponse(
                wrestler_id=wrestler_id,
                wrestler_name=name,
                status="inactive" if not is_active else "signed" if signed_by else "free_agent",
                signed_federation_name=signed_by,
                scout_level=level or 0,
                report=scouting_service.report(federation.id, wrestler_id, stats, level or 0),
            )
    return list(prospects.values())


@router.post("/federations/{federation_id}/scouting-shortlist/{wrestler_id}/scout")
def api_scout_prospect(
    federation_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Send a scout: one level closer to the prospect's real numbers, paid from the budget."""
    from game_service import scouting_service
    federation = _scouting_federation(db, federation_id)
    require_world_write_access(db, current_user, federation.world_id, federation_id)
    wrestler = _scouting_wrestler(db, wrestler_id, federation.world_id)
    try:
        result = scouting_service.scout(db, federation, wrestler)
    except scouting_service.ScoutingError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return result


@router.post("/federations/{federation_id}/scouting-shortlist", status_code=204)
def api_add_scouting_prospect(
    federation_id: str,
    data: ScoutingShortlistAdd,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Star a free agent for all promoters of this federation."""
    federation = _scouting_federation(db, federation_id)
    require_world_write_access(db, current_user, federation.world_id, federation_id)
    wrestler = _scouting_wrestler(db, data.wrestler_id, federation.world_id)
    entry = db.query(ScoutingShortlistEntryDB).filter_by(federation_id=federation_id, wrestler_id=wrestler.id)
    if entry.first() is not None:
        return Response(status_code=204)
    contracted = db.query(ContractDB.id).filter_by(
        wrestler_id=wrestler.id, world_id=federation.world_id, status="active",
    ).first()
    if not wrestler.is_active or contracted:
        raise HTTPException(status_code=409, detail="Only free agents can be added to the scouting shortlist")

    db.add(ScoutingShortlistEntryDB(federation_id=federation_id, wrestler_id=wrestler.id))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if entry.first() is None:
            raise
    return Response(status_code=204)


@router.delete("/federations/{federation_id}/scouting-shortlist/{wrestler_id}", status_code=204)
def api_remove_scouting_prospect(
    federation_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Unstar a prospect, including wrestlers who are no longer free agents."""
    federation = _scouting_federation(db, federation_id)
    require_world_write_access(db, current_user, federation.world_id, federation_id)
    _scouting_wrestler(db, wrestler_id, federation.world_id)
    db.query(ScoutingShortlistEntryDB).filter_by(federation_id=federation_id, wrestler_id=wrestler_id).delete()
    db.commit()
    return Response(status_code=204)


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
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_read_access(db, current_user, fed.world_id, allow_spectator=True)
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
    counts = booked_segment_counts(db, [s.id for s in shows])
    show_money = (
        can_read_federation(db, current_user, shows[0].world_id, federation_id)
        if shows else False
    )
    return [
        show_view(s, show_money, booked_segments=counts.get(s.id, 0))
        for s in shows
    ]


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
    from models.game_models import TagTeamDB
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_read_access(db, current_user, fed.world_id, allow_spectator=True)
    champs = db.query(ChampionshipDB).filter(
        ChampionshipDB.federation_id == federation_id,
        ChampionshipDB.is_active,
    ).all()
    ids = {w for c in champs for w in (c.current_holder_id, c.current_holder2_id) if w}
    names = {w.id: w.name for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(ids)).all()} if ids else {}
    team_ids = {c.current_holder_team_id for c in champs if c.current_holder_team_id}
    team_names = (
        {t.id: t.name for t in db.query(TagTeamDB).filter(TagTeamDB.id.in_(team_ids)).all()}
        if team_ids else {}
    )
    out = []
    for c in champs:
        updates = {"weight_limit": weights.limit_text(c.weight_class)}
        updates.update(holder_name=names.get(c.current_holder_id), holder2_name=names.get(c.current_holder2_id))
        if c.current_holder_team_id:
            updates["current_holder_team_name"] = team_names.get(c.current_holder_team_id)
        out.append(ChampionshipResponse.model_validate(c).model_copy(update=updates))
    return out


@router.get("/championships/{championship_id}/history", response_model=List[ChampionshipReignResponse])
def api_championship_history(
    championship_id: str,
    limit: int = Query(20, ge=1, le=100),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List a championship's reigns, newest first."""
    from models.game_models import TagTeamDB
    champ = db.get(ChampionshipDB, championship_id)
    if champ is None:
        raise HTTPException(status_code=404, detail="Championship not found")
    require_world_read_access(db, current_user, champ.world_id, allow_spectator=True)
    reigns = (
        db.query(ChampionshipHistoryDB)
        .filter(ChampionshipHistoryDB.championship_id == championship_id)
        .order_by(ChampionshipHistoryDB.reign_start.desc(), ChampionshipHistoryDB.id.desc())
        .limit(limit)
        .all()
    )
    wrestler_ids = {
        wid for r in reigns for wid in (r.wrestler_id, r.wrestler2_id) if wid
    }
    team_ids = {r.tag_team_id for r in reigns if r.tag_team_id}
    wrestler_names = (
        {w.id: w.name for w in db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(wrestler_ids)).all()}
        if wrestler_ids else {}
    )
    team_names = (
        {t.id: t.name for t in db.query(TagTeamDB).filter(TagTeamDB.id.in_(team_ids)).all()}
        if team_ids else {}
    )
    return [
        ChampionshipReignResponse(
            id=reign.id,
            wrestler_id=reign.wrestler_id,
            wrestler_name=wrestler_names.get(reign.wrestler_id),
            wrestler2_id=reign.wrestler2_id,
            wrestler2_name=wrestler_names.get(reign.wrestler2_id) if reign.wrestler2_id else None,
            tag_team_id=reign.tag_team_id,
            tag_team_name=team_names.get(reign.tag_team_id) if reign.tag_team_id else None,
            reign_start=reign.reign_start,
            reign_end=reign.reign_end,
            defenses=reign.defenses or 0,
            how_won=reign.how_won,
            how_lost=reign.how_lost,
        )
        for reign in reigns
    ]


# ---------------------------------------------------------------------------
# Commentary booth
# ---------------------------------------------------------------------------

class PlayByPlayAnnouncerUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=commentary_service.MAX_ANNOUNCER_NAME_CHARS)
    style: Literal["measured", "excitable", "old-school"]

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = " ".join((v or "").split())
        if not cleaned:
            raise ValueError("Play-by-play announcer name cannot be empty")
        return cleaned


class ColorAnnouncerUpdate(BaseModel):
    name: str = Field(..., min_length=1, max_length=commentary_service.MAX_ANNOUNCER_NAME_CHARS)
    style: Literal["analytical", "bombastic", "dry"]
    lean: Literal["heel", "face"]

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        cleaned = " ".join((v or "").split())
        if not cleaned:
            raise ValueError("Color announcer name cannot be empty")
        return cleaned


class CommentaryTeamUpdate(BaseModel):
    pbp: PlayByPlayAnnouncerUpdate
    color: ColorAnnouncerUpdate


@router.get("/federations/{federation_id}/commentary-team")
def api_get_commentary_team(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Get a federation's commentary booth team and allowed announcer styles."""
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_read_access(db, current_user, fed.world_id)
    had_team = fed.commentary_team is not None
    team = commentary_service.team_for_federation(fed)
    if not had_team:
        db.commit()
    return {
        "federation_id": fed.id,
        "team": team,
        "pbp_styles": list(commentary_service.PBP_STYLES),
        "color_styles": list(commentary_service.COLOR_STYLES),
        "leans": list(commentary_service.LEANS),
    }


@router.put("/federations/{federation_id}/commentary-team")
def api_update_commentary_team(
    federation_id: str,
    data: CommentaryTeamUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Customize a federation's play-by-play and color commentary booth."""
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    if current_user.role != "admin":
        require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        team = commentary_service.update_team(
            fed,
            pbp_name=data.pbp.name,
            pbp_style=data.pbp.style,
            color_name=data.color.name,
            color_style=data.color.style,
            color_lean=data.color.lean,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    db.commit()
    return {
        "federation_id": fed.id,
        "team": team,
        "pbp_styles": list(commentary_service.PBP_STYLES),
        "color_styles": list(commentary_service.COLOR_STYLES),
        "leans": list(commentary_service.LEANS),
    }
