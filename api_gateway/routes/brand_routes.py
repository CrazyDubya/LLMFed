"""Brands: split a promotion into weekly shows with their own rosters, and the yearly draft."""

from typing import Any, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_promoter_world_dep
from api_gateway.routes._common import run_route_action
from game_service import brand_service as brands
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


@router.get("/worlds/{world_id}/brands")
def api_brands(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return brands.view(db, world, fed)


@router.post("/worlds/{world_id}/brands")
def api_split(data: SplitRequest, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    plan = [b.model_dump() for b in data.brands]
    return run_route_action(
        db,
        lambda: brands.split(db, world, fed, plan, narrative_logger(db, world)),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )


@router.delete("/worlds/{world_id}/brands")
def api_unify(world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: brands.unify(db, world, fed, narrative_logger(db, world)),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )


@router.put("/worlds/{world_id}/brands/{brand_id}")
def api_update_brand(brand_id: str, data: BrandUpdate,
                     world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: brands.update(
            db, world, fed, brand_id, name=data.name, show_name=data.show_name, show_day=data.show_day),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )


@router.put("/worlds/{world_id}/brand-roster/{wrestler_id}")
def api_assign(wrestler_id: str, data: AssignRequest,
               world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: brands.assign(db, world, fed, wrestler_id, data.brand_id),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )


@router.put("/worlds/{world_id}/brand-roster/{wrestler_id}/protect")
def api_protect(wrestler_id: str, data: ProtectRequest,
                world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: brands.protect(db, world, fed, wrestler_id, data.protected),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )


@router.post("/worlds/{world_id}/brand-trades")
def api_trade(data: TradeRequest, world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: brands.trade(db, world, fed, data.wrestler_id, data.other_wrestler_id),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )


@router.put("/worlds/{world_id}/brand-titles/{championship_id}")
def api_title_brand(championship_id: str, data: BrandChoice,
                    world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Make a title one brand's, or promotion-wide again."""
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: brands.set_title_brand(db, world, fed, championship_id, data.brand_id),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )


@router.put("/worlds/{world_id}/brand-ppvs/{ppv_id}")
def api_ppv_brand(ppv_id: str, data: BrandChoice,
                  world_fed: Tuple[WorldDB, str] = Depends(require_promoter_world_dep),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Make an upcoming PPV one brand's, or the whole roster's again."""
    world, fed = world_fed
    return run_route_action(
        db,
        lambda: brands.set_ppv_brand(db, world, fed, ppv_id, data.brand_id),
        view=lambda: brands.view(db, world, fed),
        rollback_after_view=True,
    )
