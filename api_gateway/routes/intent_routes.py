"""Wrestler requests (intents): the promoter's Locker Room inbox and a wrestler's own requests."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import intent_service
from game_service.world_service import get_federation
from models.game_models import GameWrestlerDB, PlayerDB, WorldDB, WrestlerIntentDB
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

router = APIRouter(prefix="/game", tags=["game-intents"])


class IntentResolve(BaseModel):
    decision: str = Field(description="grant, deny or defer")
    note: Optional[str] = Field(default=None, max_length=500)


async def _names(db: AsyncSession, intents: List[WrestlerIntentDB]) -> Dict[str, str]:
    ids = {i.wrestler_id for i in intents} | {i.target_wrestler_id for i in intents if i.target_wrestler_id}
    if not ids:
        return {}
    return dict(list((await db.execute(select(GameWrestlerDB.id, GameWrestlerDB.name).where(GameWrestlerDB.id.in_(ids)))).all()))


async def _serialize_all(db: AsyncSession, intents: List[WrestlerIntentDB]) -> List[Dict[str, Any]]:
    names = await _names(db, intents)
    return [intent_service.serialize(i, names) for i in intents]


def _parse_statuses(status: Optional[str]) -> Optional[List[str]]:
    if not status:
        return None
    statuses = [s.strip() for s in status.split(",") if s.strip()]
    bad = [s for s in statuses if s not in intent_service.STATUSES]
    if bad:
        raise HTTPException(status_code=422, detail=f"Unknown status: {', '.join(bad)}")
    return statuses


@router.get("/federations/{federation_id}/intents")
async def api_list_federation_intents(
    federation_id: str,
    status: Optional[str] = Query(default=None, description="Comma-separated statuses"),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """The federation's Locker Room: requests from its wrestlers. Its promoter only."""
    try:
        federation = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, current_user, federation.world_id, federation_id)
    intents = await intent_service.list_intents(db, federation_id=federation_id, statuses=_parse_statuses(status))
    pending = await intent_service.list_intents(db, federation_id=federation_id, statuses=("pending",))
    return {"federation_id": federation_id, "pending_count": len(pending), "intents": await _serialize_all(db, intents)}


@router.get("/wrestlers/{wrestler_id}/intents")
async def api_list_wrestler_intents(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """A wrestler's own requests and their answers: for that wrestler's player or their promoter."""
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    player = (await db.scalars(select(PlayerDB).where(PlayerDB.user_id == current_user.user_id, PlayerDB.world_id == wrestler.world_id))).first()
    allowed = current_user.role == "admin" or (player is not None and player.wrestler_id == wrestler_id)
    if not allowed and player is not None and player.federation_id:
        federation_id = await intent_service.active_federation_id(db, wrestler.world_id, wrestler_id)
        allowed = federation_id == player.federation_id
    if not allowed:
        raise HTTPException(status_code=403, detail="You can only see your own wrestler's requests")
    intents = await intent_service.list_intents(db, wrestler_id=wrestler_id)
    return {"wrestler_id": wrestler_id, "intents": await _serialize_all(db, intents)}


@router.post("/intents/{intent_id}/resolve")
async def api_resolve_intent(
    intent_id: str,
    data: IntentResolve,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Grant, deny or defer a request. Only the promoter of the wrestler's federation."""
    intent = await db.get(WrestlerIntentDB, intent_id)
    if intent is None:
        raise HTTPException(status_code=404, detail="Request not found")
    await require_world_write_access(db, current_user, intent.world_id, intent.federation_id)
    if data.decision not in ("grant", "deny", "defer"):
        raise HTTPException(status_code=422, detail="decision must be grant, deny or defer")
    if intent.status != "pending":
        raise HTTPException(status_code=409, detail=f"Request is already {intent.status}")
    world = await db.get(WorldDB, intent.world_id)
    game_date = world.current_game_date
    if data.decision == "defer":
        payload = dict(intent.payload or {})
        payload["deferred"] = int(payload.get("deferred", 0)) + 1
        payload["last_deferred"] = game_date
        intent.payload = payload
    else:
        if (intent.target_wrestler_id and data.decision == "grant"
                and await db.get(GameWrestlerDB, intent.target_wrestler_id) is None):
            raise HTTPException(status_code=409, detail="The other wrestler is gone")
        try:
            await intent_service.resolve_intent(db, intent, data.decision, game_date, note=data.note or "")
        except ValueError as e:
            raise HTTPException(status_code=409, detail=str(e))
    await db.commit()
    await db.refresh(intent)
    return (await _serialize_all(db, [intent]))[0]
