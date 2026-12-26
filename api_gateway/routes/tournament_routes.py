"""Promoter tournament seeding and show-card booking."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import crown_service, promoter_tournament_service as tournaments
from game_service.tournament_service import TournamentFormat
from models.game_models import GameFederationDB, WorldDB


router = APIRouter(prefix="/game/worlds/{world_id}/federations/{federation_id}/tournaments", tags=["game-tournaments"])


class TournamentCreate(BaseModel):
    name: str
    format: Literal["single_elimination", "double_elimination", "round_robin"]
    wrestler_ids: list[str] = Field(min_length=2)


class BoutBooking(BaseModel):
    show_id: str


def _require_federation(db: Session, world_id: str, federation_id: str) -> None:
    if not db.query(GameFederationDB.id).filter_by(id=federation_id, world_id=world_id).first():
        raise HTTPException(status_code=404, detail="Federation not found")


def _get_tournament(db: Session, world_id: str, federation_id: str, tournament_id: str):
    tournament = tournaments.get_tournament(db, world_id, federation_id, tournament_id)
    if tournament is None:
        raise HTTPException(status_code=404, detail="Tournament not found")
    return tournament


@router.get("")
def list_tournaments(
    world_id: str, federation_id: str,
    limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
    _user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> list[dict]:
    _require_federation(db, world_id, federation_id)
    return tournaments.list_tournaments(db, world_id, federation_id, limit, offset)


class CrownStart(BaseModel):
    gender: Literal["male", "female"]


@router.get("/crowns")
def crowns(
    world_id: str, federation_id: str,
    _user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> dict:
    """King and Queen of the Ring for this promotion: whether it's the season, and each bracket."""
    _require_federation(db, world_id, federation_id)
    return crown_service.view(db, db.get(WorldDB, world_id), federation_id)


@router.post("/crowns", status_code=201)
def start_crown(
    world_id: str, federation_id: str, data: CrownStart,
    user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> dict:
    """Seed this year's bracket for one division from the promotion's biggest names."""
    _require_federation(db, world_id, federation_id)
    require_world_write_access(db, user, world_id, federation_id)
    try:
        tournament = crown_service.start(db, db.get(WorldDB, world_id), federation_id, data.gender)
    except ValueError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    view = tournaments.tournament_view(db, tournament)
    db.commit()
    return view


@router.get("/{tournament_id}")
def get_tournament(
    world_id: str, federation_id: str, tournament_id: str,
    _user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> dict:
    return tournaments.tournament_view(db, _get_tournament(db, world_id, federation_id, tournament_id))


@router.post("", status_code=201)
def create_tournament(
    world_id: str, federation_id: str, data: TournamentCreate,
    user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> dict:
    _require_federation(db, world_id, federation_id)
    require_world_write_access(db, user, world_id, federation_id)
    try:
        tournament = tournaments.create_promoter_tournament(
            db, world_id, federation_id, data.name, TournamentFormat(data.format), data.wrestler_ids,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    view = tournaments.tournament_view(db, tournament)
    db.commit()
    return view


@router.post("/{tournament_id}/bouts/{bout_id}/book", status_code=201)
def book_bout(
    world_id: str, federation_id: str, tournament_id: str, bout_id: str, data: BoutBooking,
    user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync),
) -> dict:
    _require_federation(db, world_id, federation_id)
    require_world_write_access(db, user, world_id, federation_id)
    _get_tournament(db, world_id, federation_id, tournament_id)
    try:
        tournament = tournaments.book_bout(db, world_id, federation_id, tournament_id, bout_id, data.show_id)
        view = tournaments.tournament_view(db, tournament)
        db.commit()
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except StaleDataError as error:
        raise HTTPException(status_code=409, detail="The bracket changed; refresh before booking") from error
    return view
