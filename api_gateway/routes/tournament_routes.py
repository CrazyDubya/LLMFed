"""Promoter tournament seeding and show-card booking."""

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm.exc import StaleDataError
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import promoter_tournament_service as tournaments
from game_service.tournament_service import TournamentFormat
from models.game_models import GameFederationDB
from sqlalchemy import select


router = APIRouter(prefix="/game/worlds/{world_id}/federations/{federation_id}/tournaments", tags=["game-tournaments"])


class TournamentCreate(BaseModel):
    name: str
    format: Literal["single_elimination", "double_elimination", "round_robin"]
    wrestler_ids: list[str] = Field(min_length=2)


class BoutBooking(BaseModel):
    show_id: str


async def _require_federation(db: AsyncSession, world_id: str, federation_id: str) -> None:
    if not (await db.execute(select(GameFederationDB.id).filter_by(id=federation_id, world_id=world_id))).first():
        raise HTTPException(status_code=404, detail="Federation not found")


async def _get_tournament(db: AsyncSession, world_id: str, federation_id: str, tournament_id: str):
    tournament = await tournaments.get_tournament(db, world_id, federation_id, tournament_id)
    if tournament is None:
        raise HTTPException(status_code=404, detail="Tournament not found")
    return tournament


@router.get("")
async def list_tournaments(
    world_id: str, federation_id: str,
    limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
    _user: TokenData = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> list[dict]:
    await _require_federation(db, world_id, federation_id)
    return await tournaments.list_tournaments(db, world_id, federation_id, limit, offset)


@router.get("/{tournament_id}")
async def get_tournament(
    world_id: str, federation_id: str, tournament_id: str,
    _user: TokenData = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict:
    return await tournaments.tournament_view(db, await _get_tournament(db, world_id, federation_id, tournament_id))


@router.post("", status_code=201)
async def create_tournament(
    world_id: str, federation_id: str, data: TournamentCreate,
    user: TokenData = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict:
    await _require_federation(db, world_id, federation_id)
    await require_world_write_access(db, user, world_id, federation_id)
    try:
        tournament = await tournaments.create_promoter_tournament(
            db, world_id, federation_id, data.name, TournamentFormat(data.format), data.wrestler_ids,
        )
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    view = await tournaments.tournament_view(db, tournament)
    await db.commit()
    return view


@router.post("/{tournament_id}/bouts/{bout_id}/book", status_code=201)
async def book_bout(
    world_id: str, federation_id: str, tournament_id: str, bout_id: str, data: BoutBooking,
    user: TokenData = Depends(get_current_user), db: AsyncSession = Depends(get_db),
) -> dict:
    await _require_federation(db, world_id, federation_id)
    await require_world_write_access(db, user, world_id, federation_id)
    await _get_tournament(db, world_id, federation_id, tournament_id)
    try:
        tournament = await tournaments.book_bout(db, world_id, federation_id, tournament_id, bout_id, data.show_id)
        view = await tournaments.tournament_view(db, tournament)
        await db.commit()
    except ValueError as error:
        raise HTTPException(status_code=400, detail=str(error)) from error
    except StaleDataError as error:
        raise HTTPException(status_code=409, detail="The bracket changed; refresh before booking") from error
    return view
