from sqlalchemy.ext.asyncio import AsyncSession
"""Promo battles: two wrestlers trade promos and the judge picks a winner on the words."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy
from game_service import promo_battle_service as battles
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-promo-battles"])

MAX_PROMO_CHARS = 4000


class StartBattleRequest(BaseModel):
    challenger_wrestler_id: str
    opponent_wrestler_id: str
    content: str = Field(min_length=1, max_length=MAX_PROMO_CHARS)
    promo_type: str = Field(default="in_ring", pattern=r"^(in_ring|backstage|interview)$")


class AnswerRequest(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_PROMO_CHARS)


async def _world(db: AsyncSession, world_id: str) -> WorldDB:
    world = await db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    return world


async def _fail(db: AsyncSession, e: ValueError) -> HTTPException:
    await db.rollback()
    text = str(e)
    return HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)


@router.get("/worlds/{world_id}/promo-battles")
async def api_list_battles(
    world_id: str,
    wrestler_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Recent promo battles in the world, newest first. Players in the world only."""
    await _world(db, world_id)
    await require_world_read_access(db, current_user, world_id)
    rows = await battles.list_battles(db, world_id, wrestler_id=wrestler_id)
    return {
        "answer_days": battles.ANSWER_DAYS,
        "sways_matches": battles.SWAYS_MATCHES,
        "battles": [await battles.describe(db, b, current_user.user_id) for b in rows],
    }


@router.get("/worlds/{world_id}/promo-battles/{battle_id}")
async def api_get_battle(
    world_id: str,
    battle_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    await _world(db, world_id)
    await require_world_read_access(db, current_user, world_id)
    try:
        battle = await battles.get_battle(db, world_id, battle_id)
    except ValueError as e:
        raise await _fail(db, e) from e
    return await battles.describe(db, battle, current_user.user_id)


@router.post("/worlds/{world_id}/promo-battles", status_code=201)
async def api_start_battle(
    world_id: str,
    data: StartBattleRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Call out a rival with a written promo. An AI-run rival answers at once."""
    world = await _world(db, world_id)
    await require_world_write_access(db, current_user, world_id)
    try:
        async with llm_policy.world_scope(db, world):
            battle = await battles.start_battle(
                db, world, current_user.user_id, data.challenger_wrestler_id,
                data.opponent_wrestler_id, data.content, data.promo_type,
            )
    except ValueError as e:
        raise await _fail(db, e) from e
    await db.commit()
    await db.refresh(battle)
    return await battles.describe(db, battle, current_user.user_id)


@router.post("/worlds/{world_id}/promo-battles/{battle_id}/answer")
async def api_answer_battle(
    world_id: str,
    battle_id: str,
    data: AnswerRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Answer a promo aimed at a wrestler you speak for; the judge then settles it."""
    world = await _world(db, world_id)
    await require_world_write_access(db, current_user, world_id)
    try:
        async with llm_policy.world_scope(db, world):
            battle = await battles.respond(db, world, current_user.user_id, battle_id, data.content)
    except ValueError as e:
        raise await _fail(db, e) from e
    await db.commit()
    await db.refresh(battle)
    return await battles.describe(db, battle, current_user.user_id)
