"""Contract renewals: a promoter's talks with wrestlers whose deals are ending, and a wrestler's own talks."""

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import case, select
from sqlalchemy.ext.asyncio import AsyncSession

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import contract_renewal_service as renewals
from game_service import llm_policy
from game_service.world_service import get_federation
from models.game_models import ContractRenewalDB, GameNarrativeLogDB, GameWrestlerDB, PlayerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-renewals"])


class RenewalOffer(BaseModel):
    salary_weekly: float = Field(ge=renewals.MIN_SALARY, le=1_000_000)
    length_weeks: Optional[int] = Field(default=None, ge=renewals.MIN_LENGTH_WEEKS, le=renewals.MAX_LENGTH_WEEKS)


class RenewalCounter(BaseModel):
    salary_weekly: float = Field(ge=renewals.MIN_SALARY, le=1_000_000)


def _logger(db: AsyncSession, world: WorldDB) -> Callable:
    def log_event(event_type: str, description: str, involved: list = None, importance: int = 5):
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
            event_type=event_type, description=description, involved_entities=involved or [],
            importance=importance,
        ))
    return log_event


async def _renewal(db: AsyncSession, renewal_id: str) -> ContractRenewalDB:
    renewal = await db.get(ContractRenewalDB, renewal_id)
    if renewal is None:
        raise HTTPException(status_code=404, detail="Contract talks not found")
    return renewal


async def _require_wrestler_player(db: AsyncSession, user: TokenData, renewal: ContractRenewalDB) -> None:
    player = await renewals.wrestler_player(db, renewal)
    if player is None or player.user_id != user.user_id:
        raise HTTPException(status_code=403, detail="Only this wrestler's player can answer.")


async def _act(db: AsyncSession, renewal: ContractRenewalDB, move: Callable, *args) -> Dict[str, Any]:
    world = await db.get(WorldDB, renewal.world_id)
    try:
        async with llm_policy.world_scope(db, world):
            await move(db, renewal, *args, world.current_game_date, _logger(db, world))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    await db.commit()
    await db.refresh(renewal)
    return await renewals.serialize(db, renewal)


@router.get("/federations/{federation_id}/renewals")
async def api_list_renewals(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """Contract talks at a federation, open ones first. Its promoter only."""
    try:
        federation = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, current_user, federation.world_id, federation_id)
    open_first = case((ContractRenewalDB.status.in_(renewals.OPEN), 0), else_=1)
    rows = list((await db.scalars(select(ContractRenewalDB).where(ContractRenewalDB.federation_id == federation_id).order_by(open_first, ContractRenewalDB.deadline, ContractRenewalDB.id).limit(100))).all())
    return {
        "federation_id": federation_id,
        "open_count": sum(1 for r in rows if r.status in renewals.OPEN),
        "renewals": [await renewals.serialize(db, r) for r in rows],
    }


@router.get("/wrestlers/{wrestler_id}/renewal")
async def api_wrestler_renewal(
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Dict[str, Any]:
    """A wrestler's latest contract talks: for that wrestler's player only."""
    wrestler = await db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    player = (await db.scalars(select(PlayerDB).filter_by(user_id=current_user.user_id, world_id=wrestler.world_id, wrestler_id=wrestler_id, is_active=True))).first()
    if player is None and current_user.role != "admin":
        raise HTTPException(status_code=403, detail="You can only see your own wrestler's contract talks.")
    latest = (await db.scalars(select(ContractRenewalDB).where(ContractRenewalDB.wrestler_id == wrestler_id).order_by(ContractRenewalDB.opened_date.desc(), ContractRenewalDB.id.desc()))).first()
    return {"wrestler_id": wrestler_id, "renewal": await renewals.serialize(db, latest) if latest else None}


@router.post("/renewals/{renewal_id}/offer")
async def api_offer(renewal_id: str, data: RenewalOffer, current_user: TokenData = Depends(get_current_user),
              db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The promoter offers a weekly salary and a length."""
    renewal = await _renewal(db, renewal_id)
    await require_world_write_access(db, current_user, renewal.world_id, renewal.federation_id)
    return await _act(db, renewal, renewals.promoter_offer, data.salary_weekly, data.length_weeks)


@router.post("/renewals/{renewal_id}/accept-counter")
async def api_accept_counter(renewal_id: str, current_user: TokenData = Depends(get_current_user),
                       db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    renewal = await _renewal(db, renewal_id)
    await require_world_write_access(db, current_user, renewal.world_id, renewal.federation_id)
    return await _act(db, renewal, renewals.promoter_accept_counter)


@router.post("/renewals/{renewal_id}/release")
async def api_release(renewal_id: str, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The promoter lets the wrestler go when the deal ends."""
    renewal = await _renewal(db, renewal_id)
    await require_world_write_access(db, current_user, renewal.world_id, renewal.federation_id)
    return await _act(db, renewal, renewals.promoter_release)


@router.post("/renewals/{renewal_id}/accept")
async def api_accept(renewal_id: str, current_user: TokenData = Depends(get_current_user),
               db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    renewal = await _renewal(db, renewal_id)
    await _require_wrestler_player(db, current_user, renewal)
    return await _act(db, renewal, renewals.wrestler_accept)


@router.post("/renewals/{renewal_id}/counter")
async def api_counter(renewal_id: str, data: RenewalCounter, current_user: TokenData = Depends(get_current_user),
                db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    renewal = await _renewal(db, renewal_id)
    await _require_wrestler_player(db, current_user, renewal)
    return await _act(db, renewal, renewals.wrestler_counter, data.salary_weekly)


@router.post("/renewals/{renewal_id}/walk")
async def api_walk(renewal_id: str, current_user: TokenData = Depends(get_current_user),
             db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The wrestler turns down a new deal and leaves when the current one ends."""
    renewal = await _renewal(db, renewal_id)
    await _require_wrestler_player(db, current_user, renewal)
    return await _act(db, renewal, renewals.wrestler_walk)
