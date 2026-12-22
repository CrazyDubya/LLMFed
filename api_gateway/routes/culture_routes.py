"""Locker room culture: the promoter picks how the back is run."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import culture_service
from game_service.world_service import get_federation

router = APIRouter(prefix="/game", tags=["game-culture"])


class CultureChoice(BaseModel):
    culture: str = Field(min_length=1, max_length=12)


def _fed(db: Session, federation_id: str):
    try:
        return get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/federations/{federation_id}/locker-culture")
def api_locker_culture(federation_id: str, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return culture_service.describe(fed)


@router.put("/federations/{federation_id}/locker-culture")
def api_set_locker_culture(federation_id: str, data: CultureChoice,
                           current_user: TokenData = Depends(get_current_user),
                           db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        culture_service.set_culture(fed, data.culture)
    except culture_service.CultureError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return culture_service.describe(fed)
