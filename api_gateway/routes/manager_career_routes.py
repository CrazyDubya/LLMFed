"""Play as a manager: your clients, the offers you make, and a wrestler player's answer to them."""

from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.routes.career_routes import _own
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy
from game_service import manager_career_service as agency
from models.game_models import ManagerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-manager-career"])


class Approach(BaseModel):
    wrestler_id: str = Field(min_length=1, max_length=64)
    cut: int = Field(ge=agency.CUT_MIN, le=agency.CUT_MAX)


class Talk(BaseModel):
    wrestler_id: str = Field(min_length=1, max_length=64)
    words: str = Field(min_length=1, max_length=agency.PROMO_TEXT)
    target_wrestler_id: Optional[str] = Field(default=None, max_length=64)


class Pitch(BaseModel):
    wrestler_id: str = Field(min_length=1, max_length=64)


class Lesson(BaseModel):
    skill: Literal["mic_skill", "charisma", "cunning", "interference_skill"]


class OfferAnswer(BaseModel):
    yes: bool


def _me(db: Session, user: TokenData, world_id: str) -> tuple[WorldDB, ManagerDB]:
    """The world and your manager in it. Anyone who isn't a manager there gets 404."""
    world, manager = db.get(WorldDB, world_id), agency.mine(db, world_id, user.user_id)
    if world is None or manager is None:
        raise HTTPException(status_code=404, detail="You don't play a manager here")
    require_world_write_access(db, user, world_id)
    return world, manager


def _done(db: Session, world: WorldDB, manager: ManagerDB, act) -> Dict[str, Any]:
    try:
        result = act()
    except agency.ManagerCareerError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    result = result if isinstance(result, dict) else {"text": result}
    return {**result, "me": agency.view(db, world, manager)}


@router.get("/worlds/{world_id}/my-manager")
def api_my_manager(world_id: str, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Your manager: money, name, clients and what you did lately."""
    return agency.view(db, *_me(db, current_user, world_id))


@router.get("/worlds/{world_id}/my-manager/prospects")
def api_prospects(world_id: str, search: str = Query(default="", max_length=60),
                  current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> List[Dict[str, Any]]:
    """Wrestlers with no manager, best bets first."""
    return agency.prospects(db, *_me(db, current_user, world_id), search=search)


@router.post("/worlds/{world_id}/my-manager/approach")
def api_approach(world_id: str, body: Approach, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Offer to manage someone for a cut of their pay."""
    world, me = _me(db, current_user, world_id)
    return _done(db, world, me, lambda: agency.approach(db, world, me, body.wrestler_id, body.cut))


@router.post("/worlds/{world_id}/my-manager/talk")
def api_talk(world_id: str, body: Talk, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Cut a promo for a client."""
    world, me = _me(db, current_user, world_id)
    with llm_policy.world_scope(db, world):
        return _done(db, world, me, lambda: agency.talk(
            db, world, me, body.wrestler_id, body.words, body.target_wrestler_id))


@router.post("/worlds/{world_id}/my-manager/pitch")
def api_pitch(world_id: str, body: Pitch, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Push the booker for a client's title shot."""
    world, me = _me(db, current_user, world_id)
    return _done(db, world, me, lambda: agency.pitch(db, world, me, body.wrestler_id))


@router.post("/worlds/{world_id}/my-manager/lesson")
def api_lesson(world_id: str, body: Lesson, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Pay to get better at one part of the job."""
    world, me = _me(db, current_user, world_id)
    return _done(db, world, me, lambda: agency.learn(db, world, me, body.skill))


@router.delete("/worlds/{world_id}/my-manager/clients/{wrestler_id}")
def api_drop_client(world_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Let a client go."""
    world, me = _me(db, current_user, world_id)
    return _done(db, world, me, lambda: agency.drop(db, world, me, wrestler_id))


@router.get("/worlds/{world_id}/career/{wrestler_id}/manager-offers")
def api_manager_offers(world_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> List[Dict[str, Any]]:
    """Managers who want to sign the wrestler you play."""
    _own(db, current_user, world_id, wrestler_id)
    return agency.offers_for(db, world_id, wrestler_id)


@router.put("/worlds/{world_id}/career/{wrestler_id}/manager-offers/{manager_id}")
def api_answer_manager(world_id: str, wrestler_id: str, manager_id: str, body: OfferAnswer,
                       current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Say yes or no to a manager's offer."""
    world = _own(db, current_user, world_id, wrestler_id)
    return _answered(db, lambda: agency.answer_offer(db, world, wrestler_id, manager_id, body.yes))


@router.delete("/worlds/{world_id}/career/{wrestler_id}/manager")
def api_fire_manager(world_id: str, wrestler_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Let the player who manages you go."""
    world = _own(db, current_user, world_id, wrestler_id)
    return _answered(db, lambda: agency.leave(db, world, wrestler_id))


def _answered(db: Session, act) -> Dict[str, Any]:
    try:
        text = act()
    except agency.ManagerCareerError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return {"text": text}
