"""Who owns a ring name: buy it, sell it or start again under a new one."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import name_rights_service as rights
from game_service.live_show_service import narrative_logger
from models.game_models import GameWrestlerDB

router = APIRouter(prefix="/game", tags=["game-name-rights"])


class ForSale(BaseModel):
    for_sale: bool


class NewName(BaseModel):
    """Leave the name out and one is found for them."""
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)


def _all(db: Session, user: TokenData, federation_id: str, wrestler_id: str):
    world, fed = own_promotion(db, user, federation_id)
    wrestler = db.get(GameWrestlerDB, wrestler_id)
    if wrestler is None or wrestler.world_id != world.id:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    return world, fed, wrestler


@router.get("/federations/{federation_id}/name-rights")
def api_name_rights(federation_id: str, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    return rights.view(db, *own_promotion(db, current_user, federation_id))


@router.post("/federations/{federation_id}/name-rights/{wrestler_id}/buy")
def api_buy_name(federation_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """From the wrestler if nobody owns it, or from the promotion that does."""
    world, fed, wrestler = _all(db, current_user, federation_id, wrestler_id)
    with changing(db):
        if rights.is_owned(db, world, wrestler):
            log = narrative_logger(db, world)
            rights.buy_from_owner(db, world, fed, wrestler, lambda text, **_who: log("name_sold", text, [wrestler_id], 3))
        else:
            rights.buy_from_wrestler(db, world, fed, wrestler)
    return rights.view(db, world, fed)


@router.put("/federations/{federation_id}/name-rights/{wrestler_id}")
def api_for_sale(federation_id: str, wrestler_id: str, body: ForSale, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed, wrestler = _all(db, current_user, federation_id, wrestler_id)
    with changing(db):
        rights.set_for_sale(db, world, fed, wrestler, body.for_sale)
    return rights.view(db, world, fed)


@router.post("/federations/{federation_id}/name-rights/{wrestler_id}/new-name")
def api_new_name(federation_id: str, wrestler_id: str, body: NewName, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed, wrestler = _all(db, current_user, federation_id, wrestler_id)
    with changing(db):
        rights.rename(db, world, fed, wrestler, body.name, narrative_logger(db, world))
    return rights.view(db, world, fed)
