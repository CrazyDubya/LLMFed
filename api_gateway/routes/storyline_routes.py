"""Storyline routes: storyline CRUD, advancement."""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    StorylineCreate, StorylineAdvance, StorylineResponse, FeudStoryResponse,
)
from models.game_models import (
    GameWrestlerDB, StorylineDB, StorylineParticipantDB, ContractDB,
)
from game_service import llm_policy
from game_service.world_service import get_world
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-storyline"])


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


async def _wrestler_names(db: AsyncSession, wrestler_ids: List[str]) -> dict:
    """Batch-fetch wrestler names, avoiding a query per participant."""
    if not wrestler_ids:
        return {}
    rows = list((await db.scalars(select(GameWrestlerDB).where(GameWrestlerDB.id.in_(set(wrestler_ids))))).all())
    return {w.id: w.name for w in rows}


def _storyline_response(storyline: StorylineDB, participants: list) -> StorylineResponse:
    return StorylineResponse(
        id=storyline.id,
        world_id=storyline.world_id,
        federation_id=storyline.federation_id,
        name=storyline.name,
        storyline_type=storyline.storyline_type,
        status=storyline.status,
        description=storyline.description,
        heat=storyline.heat,
        start_date=storyline.start_date,
        end_date=storyline.end_date,
        resolution=storyline.planned_blowoff if storyline.status == "resolved" else None,
        blowoff=(storyline.ai_notes or {}).get("blowoff"),
        participants=participants,
    )


# ---------------------------------------------------------------------------
# Storylines
# ---------------------------------------------------------------------------

@router.get("/storylines/{storyline_id}/story", response_model=FeudStoryResponse)
async def api_storyline_story(
    storyline_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """A feud told in order: how it started, the matches, promos and angles, and how it ended."""
    from game_service import feud_story
    storyline = await db.get(StorylineDB, storyline_id)
    if storyline is None:
        raise HTTPException(status_code=404, detail="Storyline not found")
    return await feud_story.story(db, storyline)


@router.get("/worlds/{world_id}/storylines", response_model=List[StorylineResponse])
async def api_list_storylines(
    world_id: str,
    status: Optional[str] = None,
    federation_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """List storylines in a world."""
    stmt = select(StorylineDB).where(StorylineDB.world_id == world_id)
    if status:
        stmt = stmt.where(StorylineDB.status == status)
    if federation_id:
        stmt = stmt.where(StorylineDB.federation_id == federation_id)
    storylines = list((await db.scalars(stmt.order_by(StorylineDB.heat.desc()).limit(limit))).all())

    storyline_ids = [sl.id for sl in storylines]
    parts_by_storyline: dict = {}
    if storyline_ids:
        all_parts = list((await db.scalars(select(StorylineParticipantDB).where(StorylineParticipantDB.storyline_id.in_(storyline_ids)))).all())
        for p in all_parts:
            parts_by_storyline.setdefault(p.storyline_id, []).append(p)
        names = await _wrestler_names(db, [p.wrestler_id for p in all_parts])
    else:
        names = {}

    results = []
    for sl in storylines:
        participants = [
            {
                "wrestler_id": p.wrestler_id,
                "wrestler_name": names.get(p.wrestler_id, "Unknown"),
                "role": p.role,
            }
            for p in parts_by_storyline.get(sl.id, [])
        ]
        results.append(_storyline_response(sl, participants))
    return results


@router.post("/worlds/{world_id}/storylines", response_model=StorylineResponse, status_code=201)
async def api_create_storyline(
    world_id: str,
    data: StorylineCreate,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Promoter creates a storyline between wrestlers."""
    from game_service.storyline_service import create_storyline as sl_create
    try:
        world = await get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    federation_id = data.federation_id
    if not federation_id:
        contract = (await db.scalars(select(ContractDB).filter_by(wrestler_id=data.wrestler_ids[0], status="active"))).first()
        federation_id = contract.federation_id if contract else None

    await require_world_write_access(db, current_user, world_id, federation_id)

    try:
        async with llm_policy.world_scope(db, world):
            storyline = await sl_create(
                db, world_id, federation_id,
                wrestler_ids=data.wrestler_ids,
                storyline_type=data.storyline_type,
                name=data.name,
                description=data.description,
                game_date=world.current_game_date,
            )
        await db.commit()
        names = await _wrestler_names(db, data.wrestler_ids)
        roles = ["protagonist", "antagonist"] + ["ally"] * max(0, len(data.wrestler_ids) - 2)
        participants = [
            {"wrestler_id": wid, "wrestler_name": names.get(wid, "Unknown"), "role": role}
            for wid, role in zip(data.wrestler_ids, roles)
        ]
        return _storyline_response(storyline, participants)
    except ValueError as e:
        _handle_value_error(e)


@router.patch("/storylines/{storyline_id}", response_model=StorylineResponse)
async def api_advance_storyline(
    storyline_id: str,
    data: StorylineAdvance,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Advance a storyline's status or boost its heat."""
    storyline = await db.get(StorylineDB, storyline_id)
    if not storyline:
        raise HTTPException(status_code=404, detail="Storyline not found")
    await require_world_write_access(db, current_user, storyline.world_id, storyline.federation_id)

    if data.status and data.status in ("brewing", "active", "climax", "resolved"):
        storyline.status = data.status
        if data.status == "resolved":
            world = await get_world(db, storyline.world_id)
            storyline.end_date = world.current_game_date if world else None
    if data.heat_boost:
        storyline.heat = max(0, min(100, storyline.heat + data.heat_boost))

    await db.commit()
    await db.refresh(storyline)

    parts = list((await db.scalars(select(StorylineParticipantDB).filter_by(storyline_id=storyline_id))).all())
    names = await _wrestler_names(db, [p.wrestler_id for p in parts])
    participants = [
        {"wrestler_id": p.wrestler_id, "wrestler_name": names.get(p.wrestler_id, "Unknown"), "role": p.role}
        for p in parts
    ]
    return _storyline_response(storyline, participants)
