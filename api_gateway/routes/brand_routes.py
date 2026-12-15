"""Brands: split a promotion into weekly shows with their own rosters, and the yearly draft."""

from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import brand_service as brands
from game_service import season_service
from game_service.live_show_service import narrative_logger
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-brands"])


class BrandPlan(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    show_name: str = Field(min_length=1, max_length=60)
    show_day: int = Field(ge=0, le=6)


class SplitRequest(BaseModel):
    brands: List[BrandPlan] = Field(min_length=2, max_length=3)


class BrandUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=40)
    show_name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    show_day: Optional[int] = Field(default=None, ge=0, le=6)


class AssignRequest(BaseModel):
    brand_id: str = Field(min_length=1, max_length=64)


class TradeRequest(BaseModel):
    wrestler_id: str = Field(min_length=1, max_length=64)
    other_wrestler_id: str = Field(min_length=1, max_length=64)


class ProtectRequest(BaseModel):
    protected: bool = True


class BrandChoice(BaseModel):
    brand_id: Optional[str] = Field(default=None, max_length=64)  # None: promotion-wide


def _mine(db: Session, user: TokenData, world_id: str) -> Tuple[WorldDB, str]:
    """Only a promoter in this world, for their own promotion. Anyone else gets 404."""
    fed = season_service.promoter_federation(db, world_id, user.user_id)
    world = db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_write_access(db, user, world_id, fed)
    return world, fed


def _act(db: Session, world: WorldDB, fed: str, fn: Callable[[], Any]) -> Dict[str, Any]:
    try:
        fn()
    except ValueError as e:
        db.rollback()
        text = str(e)
        raise HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)
    db.commit()
    result = brands.view(db, world, fed)
    db.rollback()
    return result


@router.get("/worlds/{world_id}/brands")
def api_brands(world_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return brands.view(db, world, fed)


@router.post("/worlds/{world_id}/brands")
def api_split(world_id: str, data: SplitRequest, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    plan = [b.model_dump() for b in data.brands]
    return _act(db, world, fed, lambda: brands.split(db, world, fed, plan, narrative_logger(db, world)))


@router.delete("/worlds/{world_id}/brands")
def api_unify(world_id: str, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: brands.unify(db, world, fed, narrative_logger(db, world)))


@router.put("/worlds/{world_id}/brands/{brand_id}")
def api_update_brand(world_id: str, brand_id: str, data: BrandUpdate,
                     current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: brands.update(
        db, world, fed, brand_id, name=data.name, show_name=data.show_name, show_day=data.show_day))


@router.put("/worlds/{world_id}/brand-roster/{wrestler_id}")
def api_assign(world_id: str, wrestler_id: str, data: AssignRequest,
               current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: brands.assign(db, world, fed, wrestler_id, data.brand_id))


@router.put("/worlds/{world_id}/brand-roster/{wrestler_id}/protect")
def api_protect(world_id: str, wrestler_id: str, data: ProtectRequest,
                current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: brands.protect(db, world, fed, wrestler_id, data.protected))


@router.post("/worlds/{world_id}/brand-trades")
def api_trade(world_id: str, data: TradeRequest, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: brands.trade(db, world, fed, data.wrestler_id, data.other_wrestler_id))


@router.put("/worlds/{world_id}/brand-titles/{championship_id}")
def api_title_brand(world_id: str, championship_id: str, data: BrandChoice,
                    current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Make a title one brand's, or promotion-wide again."""
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: brands.set_title_brand(db, world, fed, championship_id, data.brand_id))


@router.put("/worlds/{world_id}/brand-ppvs/{ppv_id}")
def api_ppv_brand(world_id: str, ppv_id: str, data: BrandChoice,
                  current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Make an upcoming PPV one brand's, or the whole roster's again."""
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: brands.set_ppv_brand(db, world, fed, ppv_id, data.brand_id))
