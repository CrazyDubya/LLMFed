"""Feud templates: preview a feud's beats on the calendar, then start it."""

from typing import Any, Dict, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import feud_template_service as fts
from game_service.world_service import get_federation, lock_world_for_tick
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-feud-templates"])
Kind = Literal["revenge", "jealousy", "underdog", "betrayal"]


class StartFeud(BaseModel):
    kind: Kind
    protagonist_id: str
    antagonist_id: str


def _fed(db: Session, federation_id: str):
    try:
        return get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/federations/{federation_id}/feud-templates/plan")
def api_feud_plan(federation_id: str, kind: Kind = Query(...), protagonist_id: str = Query(...),
                  antagonist_id: str = Query(...), current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Preview a template's beats on the promotion's calendar. Changes nothing."""
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    try:
        return fts.plan(db, db.get(WorldDB, fed.world_id), fed, kind, protagonist_id, antagonist_id)
    except fts.TemplateError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/federations/{federation_id}/feud-templates", status_code=201)
def api_start_feud(federation_id: str, data: StartFeud, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Start the feud with its plan saved on it. Their promoter only."""
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    world = lock_world_for_tick(db, fed.world_id)
    try:
        out = fts.start(db, world, fed, data.kind, data.protagonist_id, data.antagonist_id)
    except fts.TemplateError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return out
