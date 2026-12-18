import inspect
from sqlalchemy.ext.asyncio import AsyncSession
"""The business office: ticket prices, production, TV talks and sponsors. The promoter's own screen."""

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import business_office, llm_policy
from game_service.world_service import get_federation
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-business"])


class BusinessLevers(BaseModel):
    ticket_level: Optional[str] = Field(default=None, pattern=r"^(cheap|standard|premium)$")
    production_level: Optional[str] = Field(default=None, pattern=r"^(lean|standard|lavish)$")


class TvMove(BaseModel):
    move: str = Field(pattern=r"^(open|counter|accept|walk)$")
    ask: Optional[float] = Field(default=None, gt=0, le=10_000_000)


class SponsorMove(BaseModel):
    sponsor_id: str = Field(min_length=1, max_length=64)
    action: str = Field(pattern=r"^(accept|decline|end)$")


async def _office(db: AsyncSession, user: TokenData, federation_id: str) -> tuple[WorldDB, GameFederationDB]:
    try:
        fed = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, user, fed.world_id, federation_id)
    return await db.get(WorldDB, fed.world_id), fed


async def _act(db: AsyncSession, world: WorldDB, fed: GameFederationDB, move: Callable[[], Any]) -> Dict[str, Any]:
    try:
        res = move()
        if inspect.isawaitable(res):
            await res
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    return await business_office.serialize(db, world, fed)


@router.get("/federations/{federation_id}/business")
async def api_business(federation_id: str, current_user: TokenData = Depends(get_current_user),
                 db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The business office: levers, TV deal and talks, sponsors, last week's books. Its promoter only."""
    world, fed = await _office(db, current_user, federation_id)
    view = await business_office.serialize(db, world, fed)
    await db.commit()
    return view


@router.put("/federations/{federation_id}/business/levers")
async def api_set_levers(federation_id: str, data: BusinessLevers, current_user: TokenData = Depends(get_current_user),
                   db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _office(db, current_user, federation_id)
    return await _act(db, world, fed, lambda: business_office.set_levers(db, fed, data.ticket_level, data.production_level))


@router.post("/federations/{federation_id}/business/tv")
async def api_tv(federation_id: str, data: TvMove, current_user: TokenData = Depends(get_current_user),
           db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Open talks with a network, counter its offer, accept it, or walk away."""
    world, fed = await _office(db, current_user, federation_id)

    async def move():
        if data.move == "open":
            async with llm_policy.world_scope(db, world):
                return await business_office.open_talks(db, world, fed)
        if data.move == "counter":
            if data.ask is None:
                raise ValueError("Say what you're asking for.")
            return await business_office.counter(db, world, fed, data.ask)
        if data.move == "accept":
            return await business_office.accept(db, world, fed)
        return await business_office.walk(db, world, fed)

    return await _act(db, world, fed, move)


@router.post("/federations/{federation_id}/business/sponsors")
async def api_sponsor(federation_id: str, data: SponsorMove, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Accept or decline a sponsor's offer, or end a signed deal."""
    world, fed = await _office(db, current_user, federation_id)
    return await _act(db, world, fed, lambda: business_office.answer_sponsor(db, world, fed, data.sponsor_id, data.action))
