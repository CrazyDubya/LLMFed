"""Title lineage across unifications, and splitting a new title off an old one."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import unification_service
from game_service.world_service import get_federation
from models.game_models import ChampionshipDB

router = APIRouter(prefix="/game", tags=["game-unification"])


class SplitRequest(BaseModel):
    name: str = Field(min_length=3, max_length=100)


@router.get("/championships/{championship_id}/lineage")
def api_title_lineage(championship_id: str, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Every reign, including those of titles unified into this one. Public, like the title's history."""
    title = db.get(ChampionshipDB, championship_id)
    if title is None:
        raise HTTPException(status_code=404, detail="Championship not found")
    return unification_service.lineage(db, title)


@router.post("/federations/{federation_id}/championships/{championship_id}/split", status_code=201)
def api_split_title(federation_id: str, championship_id: str, data: SplitRequest,
                    current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        child = unification_service.split(db, fed.id, championship_id, data.name)
    except unification_service.UnificationError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return {"championship_id": child.id, "name": child.name, "prestige": child.prestige,
            "parent_id": child.parent_id}


@router.get("/federations/{federation_id}/championships/retired")
def api_retired_titles(federation_id: str, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Titles the promotion has put away. Public, like title histories."""
    from game_service import title_retirement_service
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"federation_id": fed.id, "titles": title_retirement_service.retired(db, fed.id)}


@router.post("/federations/{federation_id}/championships/{championship_id}/revive")
def api_revive_title(federation_id: str, championship_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Bring a retired title back, vacant, with its history. (Retiring is the Workshop's.)"""
    from game_service import title_retirement_service
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        result = title_retirement_service.revive(db, fed.id, championship_id)
    except title_retirement_service.RetirementError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return result
