"""Win a contract: start a contest, watch it, vote, and overrule the vote once."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion, require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import contest_service
from game_service.live_show_service import narrative_logger
from models.core_models import WorldDB
from models.game_models import GameFederationDB, PlayerDB

router = APIRouter(prefix="/game", tags=["game-contests"])


class ContestStart(BaseModel):
    title: str = Field(default="Win a Contract", max_length=contest_service.NAME_LIMIT)


class Pick(BaseModel):
    wrestler_id: str = Field(max_length=64)


def _page(db: Session, world: WorldDB, user: TokenData) -> Dict[str, Any]:
    return {"contests": contest_service.view(db, world, user.user_id), "weekly_cost": contest_service.WEEKLY,
            "hopefuls": contest_service.HOPEFULS, "salary": contest_service.SALARY}


@router.get("/worlds/{world_id}/contests")
def api_contests(world_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The contests for a contract that are on, and the last one each promotion ran."""
    require_world_read_access(db, current_user, world_id)
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    return _page(db, world, current_user)


@router.post("/federations/{federation_id}/contest", status_code=201)
def api_start_contest(federation_id: str, body: ContestStart, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Put on a contest: nine hopefuls, and the first challenge today."""
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        contest_service.start(db, world, fed, body.title, narrative_logger(db, world))
    return _page(db, world, current_user)


@router.post("/federations/{federation_id}/contest/save")
def api_overrule(federation_id: str, body: Pick, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Keep one of the bottom two whatever the vote says, once a contest."""
    world, _fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        contest_service.overrule(db, world, federation_id, body.wrestler_id)
    return _page(db, world, current_user)


@router.post("/worlds/{world_id}/contests/{federation_id}/vote")
def api_vote(world_id: str, federation_id: str, body: Pick, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Vote to keep one of the bottom two. Anyone in the world but the promoter whose contest it is."""
    require_world_read_access(db, current_user, world_id)
    world, fed = db.get(WorldDB, world_id), db.get(GameFederationDB, federation_id)
    if world is None or fed is None or fed.world_id != world_id:
        raise HTTPException(status_code=404, detail="Not found")
    if db.query(PlayerDB.id).filter_by(user_id=current_user.user_id, federation_id=federation_id, is_active=True).first():
        raise HTTPException(status_code=409, detail="It's your contest. You can overrule the vote once instead.")
    with changing(db):
        contest_service.vote(db, world, federation_id, current_user.user_id, body.wrestler_id)
    return _page(db, world, current_user)
