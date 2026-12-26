"""The sandbox switch: change your own solo world by hand."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import sandbox_service
from models.core_models import WorldDB
from models.game_models import GameFederationDB, GameWrestlerDB

router = APIRouter(prefix="/game", tags=["game-sandbox"])


class PromotionChange(BaseModel):
    budget: Optional[float] = Field(default=None, ge=-1_000_000_000, le=1_000_000_000, allow_inf_nan=False)
    prestige: Optional[int] = Field(default=None, ge=0, le=100)


class WrestlerChange(BaseModel):
    popularity: Optional[int] = Field(default=None, ge=0, le=100)
    morale: Optional[int] = Field(default=None, ge=0, le=100)
    condition: Optional[int] = Field(default=None, ge=0, le=100)
    stats: Optional[Dict[str, int]] = None
    # 0 heals them; anything more puts them out for that long.
    injured_weeks: Optional[int] = Field(default=None, ge=0, le=52)
    contract_ends: Optional[str] = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


def _world(db: Session, user: TokenData, world_id: str) -> WorldDB:
    require_world_write_access(db, user, world_id)
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    return world


@router.get("/worlds/{world_id}/sandbox")
def api_sandbox(world_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Whether this world is a sandbox, and everything you can change if it is."""
    return sandbox_service.view(db, _world(db, current_user, world_id), current_user.user_id)


@router.post("/worlds/{world_id}/sandbox")
def api_sandbox_on(world_id: str, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Make your solo world a sandbox, for good."""
    world = _world(db, current_user, world_id)
    with changing(db):
        sandbox_service.switch_on(world, current_user.user_id)
    return sandbox_service.view(db, world, current_user.user_id)


@router.patch("/worlds/{world_id}/sandbox/promotions/{federation_id}")
def api_sandbox_promotion(world_id: str, federation_id: str, body: PromotionChange,
                          current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Set a promotion's money or prestige."""
    world = _world(db, current_user, world_id)
    fed = db.get(GameFederationDB, federation_id)
    if fed is None or fed.world_id != world_id:
        raise HTTPException(status_code=404, detail="Federation not found")
    with changing(db):
        sandbox_service.check(world, current_user.user_id)
        sandbox_service.set_promotion(world, fed, body.model_dump())
    return sandbox_service.view(db, world, current_user.user_id)


@router.patch("/worlds/{world_id}/sandbox/wrestlers/{wrestler_id}")
def api_sandbox_wrestler(world_id: str, wrestler_id: str, body: WrestlerChange,
                         current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Set a wrestler's skills, popularity, morale, condition, injury or contract end."""
    world = _world(db, current_user, world_id)
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None or wrestler.world_id != world_id:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    with changing(db):
        sandbox_service.check(world, current_user.user_id)
        if any(not 1 <= v <= 100 for v in (body.stats or {}).values()):
            raise ValueError("Skills run from 1 to 100.")
        sandbox_service.set_wrestler(db, world, wrestler, body.model_dump())
    return sandbox_service.view(db, world, current_user.user_id)
