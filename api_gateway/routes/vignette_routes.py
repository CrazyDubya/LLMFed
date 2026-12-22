"""Debut vignettes: build anticipation for a new signing before their first match."""

from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import vignette_service
from game_service.world_service import get_federation, lock_world_for_tick
from models.game_models import DebutVignetteDB, GameWrestlerDB

router = APIRouter(prefix="/game", tags=["game-vignettes"])


class VignetteRun(BaseModel):
    wrestler_id: str
    weeks: int = Field(default=3, ge=vignette_service.MIN_WEEKS, le=vignette_service.MAX_WEEKS)
    kind: Literal["debut", "return"] = "debut"


def _federation(db: Session, federation_id: str):
    try:
        return get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/federations/{federation_id}/vignettes")
def api_vignettes(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The promotion's vignette runs and who could still get one."""
    fed = _federation(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return vignette_service.listing(db, fed)


@router.post("/federations/{federation_id}/vignettes", status_code=201)
def api_start_vignettes(
    federation_id: str,
    data: VignetteRun,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Start a run of debut vignettes, or return vignettes for an injured star. Their promoter only."""
    fed = _federation(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    world = lock_world_for_tick(db, fed.world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    wrestler = db.get(GameWrestlerDB, data.wrestler_id)
    if wrestler is None or wrestler.world_id != world.id:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    try:
        row = vignette_service.start(db, fed, wrestler, data.weeks, world.current_game_date, data.kind)
    except vignette_service.VignetteError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return vignette_service.serialize(db, row)


@router.delete("/vignettes/{vignette_id}")
def api_cancel_vignettes(
    vignette_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Call off a run of vignettes. Their promoter only."""
    row = db.get(DebutVignetteDB, vignette_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Vignettes not found")
    require_world_write_access(db, current_user, row.world_id, row.federation_id)
    world = lock_world_for_tick(db, row.world_id)
    try:
        vignette_service.cancel(db, row, world.current_game_date if world else None)
    except vignette_service.VignetteError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return vignette_service.serialize(db, row)
