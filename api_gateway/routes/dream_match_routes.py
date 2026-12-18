from sqlalchemy.ext.asyncio import AsyncSession
"""Dream matches: exhibitions between wrestlers from any of your worlds or checkpoints. Never canon."""

from typing import Any, Dict, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.security import TokenData, get_current_user
from game_service import dream_match_service as dreams
from game_service.world_service import get_player_for_user
from models.game_models import DreamMatchDB

router = APIRouter(prefix="/game/worlds", tags=["dream-matches"])

Format = Literal["singles", "triple_threat", "fatal_four_way", "tag_team", "i_quit", "last_man_standing", "cage"]


class DreamPick(BaseModel):
    source: str = Field(..., max_length=80, description="world:<id> for a world now, snapshot:<id> for a checkpoint")
    wrestler_id: str = Field(..., max_length=80)


class DreamMatchRequest(BaseModel):
    match_type: Format = "singles"
    entrants: List[DreamPick] = Field(default_factory=list, max_length=4)


async def _require_player(db: AsyncSession, user_id: str, world_id: str) -> None:
    try:
        await get_player_for_user(db, user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")


@router.get("/{world_id}/dream-matches")
async def api_dream_matches(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Where you can pick wrestlers from, the formats, and the dream matches you've run from this world."""
    await _require_player(db, current_user.user_id, world_id)
    return {
        "formats": [{"key": k, "label": f["label"], "size": f["sizes"][0]} for k, f in dreams.FORMATS.items()],
        "sources": await dreams.sources(db, current_user.user_id, world_id),
        "history": await dreams.history(db, current_user.user_id, world_id),
    }


@router.get("/{world_id}/dream-matches/roster")
async def api_dream_roster(
    world_id: str,
    source: str = Query(..., max_length=80),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The wrestlers in one of your worlds now, or in one of its checkpoints."""
    await _require_player(db, current_user.user_id, world_id)
    try:
        return await dreams.roster(db, current_user.user_id, source)
    except LookupError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{world_id}/dream-matches")
async def api_run_dream_match(
    world_id: str,
    data: DreamMatchRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Run an exhibition. Nothing in any world changes."""
    await _require_player(db, current_user.user_id, world_id)
    try:
        row = await dreams.run(db, current_user.user_id, world_id, data.match_type,
                         [p.model_dump() for p in data.entrants])
    except LookupError as e:
        await db.rollback()
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    await db.commit()
    await db.refresh(row)
    return dreams.serialize(row)


@router.get("/{world_id}/dream-matches/{dream_id}")
async def api_dream_match(
    world_id: str,
    dream_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """One dream match, move by move. Only the person who ran it."""
    await _require_player(db, current_user.user_id, world_id)
    row = await db.get(DreamMatchDB, dream_id)
    if row is None or row.world_id != world_id or row.user_id != current_user.user_id:
        raise HTTPException(status_code=404, detail="Dream match not found")
    return dreams.serialize(row)
