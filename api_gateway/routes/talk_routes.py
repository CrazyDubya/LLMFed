"""Backstage talks and incidents: a promoter's word with their wrestlers. Private to that promoter."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import backstage_talk_service as talks
from game_service import incident_service as incidents
from game_service import llm_policy
from game_service.world_service import get_federation, lock_world_for_tick
from models.game_models import BackstageIncidentDB, BackstageTalkDB, GameFederationDB, GameWrestlerDB, WorldDB
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/game", tags=["game-talks"])

Approach = Literal["praise", "listen", "promise_match", "promise_title_shot", "discuss_contract"]


class TalkRequest(BaseModel):
    wrestler_id: str
    approach: Approach
    words: Optional[str] = Field(default=None, max_length=talks.MAX_WORDS)
    championship_id: Optional[str] = None


class IncidentResponse(BaseModel):
    response: Literal["fine", "suspend", "talk", "storyline"]
    weeks: int = Field(default=2, ge=incidents.SUSPEND_WEEKS[0], le=incidents.SUSPEND_WEEKS[1])


async def _federation(db: AsyncSession, user: TokenData, federation_id: str) -> GameFederationDB:
    try:
        federation = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, user, federation.world_id, federation_id)
    return federation


@router.get("/federations/{federation_id}/talks")
async def api_list_talks(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The roster to talk with, the federation's titles, and recent talks. Its promoter only."""
    federation = await _federation(db, current_user, federation_id)
    world = await db.get(WorldDB, federation.world_id)
    recent = list((await db.scalars(select(BackstageTalkDB).where(BackstageTalkDB.federation_id == federation_id).order_by(BackstageTalkDB.talk_date.desc(), BackstageTalkDB.created_at.desc()).limit(30))).all())
    return {
        "federation_id": federation_id,
        "game_date": world.current_game_date,
        "cooldown_days": talks.COOLDOWN_DAYS,
        "roster": await talks.roster(db, federation),
        "titles": await talks.titles(db, federation),
        "talks": [await talks.serialize(db, t) for t in recent],
    }


@router.post("/federations/{federation_id}/talks")
async def api_talk(
    federation_id: str,
    data: TalkRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Hold a backstage talk. The outcome follows the rules; the reply is the wrestler's voice."""
    federation = await _federation(db, current_user, federation_id)
    world = await lock_world_for_tick(db, federation.world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    wrestler = await db.get(GameWrestlerDB, data.wrestler_id)
    if wrestler is None or wrestler.world_id != world.id:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    try:
        async with llm_policy.world_scope(db, world):
            row = await talks.talk(db, federation, wrestler, data.approach, world.current_game_date,
                       words=data.words, championship_id=data.championship_id)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    await db.refresh(row)
    return await talks.serialize(db, row)


@router.get("/federations/{federation_id}/incidents")
async def api_list_incidents(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Trouble in the locker room waiting on the promoter, and how recent trouble was handled. Its promoter only."""
    federation = await _federation(db, current_user, federation_id)
    world = await db.get(WorldDB, federation.world_id)
    out = await incidents.overview(db, federation, world.current_game_date)
    out["enabled"] = incidents.enabled(world)
    return out


@router.post("/incidents/{incident_id}/respond")
async def api_respond_to_incident(
    incident_id: str,
    data: IncidentResponse,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Handle an incident: a fine, a suspension, a talk, or a storyline."""
    row = await db.get(BackstageIncidentDB, incident_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    await _federation(db, current_user, row.federation_id)
    world = await lock_world_for_tick(db, row.world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    await db.refresh(row)
    try:
        await incidents.respond(db, row, data.response, world.current_game_date, weeks=data.weeks)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    await db.refresh(row)
    return await incidents.serialize(db, row)
