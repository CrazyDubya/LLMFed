from sqlalchemy.ext.asyncio import AsyncSession
"""While you were away: a player's digest of the days they missed."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from agent_service.database import get_db
from api_gateway.security import TokenData, get_current_user
from game_service import away_digest_service, needs_you_service
from game_service.world_service import get_player_for_user, get_world
from models.core_models import PlayerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-digest"])


class DigestSection(BaseModel):
    lines: List[str]
    more: int


class AwayDigestResponse(BaseModel):
    world_id: str
    days_away: int
    since_date: str
    until_date: str
    since_tick: int
    until_tick: int
    opener: str
    written_by_ai: bool
    sections: Dict[str, DigestSection]


class NeedsYouItem(BaseModel):
    kind: str
    text: str
    screen: str
    due: Optional[str] = None


class NeedsYouResponse(BaseModel):
    items: List[NeedsYouItem]
    more: int


async def _player_and_world(db: AsyncSession, user: TokenData, world_id: str) -> tuple[PlayerDB, WorldDB]:
    try:
        world = await get_world(db, world_id)
        player = await get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")
    return player, world


@router.get("/worlds/{world_id}/digest", response_model=AwayDigestResponse)
async def api_get_digest(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """What changed for you since you last caught up. Only your own records and public lines."""
    player, world = await _player_and_world(db, current_user, world_id)
    digest = await away_digest_service.build(db, world, player)
    await db.commit()
    return digest


@router.post("/worlds/{world_id}/digest/seen", status_code=204)
async def api_mark_digest_seen(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """You've caught up: the next digest starts from today."""
    player, world = await _player_and_world(db, current_user, world_id)
    away_digest_service.mark_seen(player, world)
    await db.commit()


@router.get("/worlds/{world_id}/needs-you", response_model=NeedsYouResponse)
async def api_get_needs_you(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The decisions waiting on your promotion today, soonest first. Only your own records."""
    player, world = await _player_and_world(db, current_user, world_id)
    return await needs_you_service.build(db, world, player)
