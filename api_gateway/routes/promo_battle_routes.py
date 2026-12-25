"""Promo battles: two wrestlers trade promos and the judge picks a winner on the words."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy
from game_service import promo_battle_service as battles
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-promo-battles"])

MAX_PROMO_CHARS = 4000


class Spoken(BaseModel):
    """How it was said, timed by the browser: seconds from first word to last, and stops of over a second."""
    seconds: float = Field(gt=0, le=1800, allow_inf_nan=False)
    pauses: int = Field(ge=0, le=500)


class StartBattleRequest(BaseModel):
    challenger_wrestler_id: str
    opponent_wrestler_id: str
    content: str = Field(min_length=1, max_length=MAX_PROMO_CHARS)
    promo_type: str = Field(default="in_ring", pattern=r"^(in_ring|backstage|interview)$")
    spoken: Optional[Spoken] = None


class AnswerRequest(BaseModel):
    content: str = Field(min_length=1, max_length=MAX_PROMO_CHARS)
    spoken: Optional[Spoken] = None


def _world(db: Session, world_id: str) -> WorldDB:
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    return world


def _fail(db: Session, e: ValueError) -> HTTPException:
    db.rollback()
    text = str(e)
    return HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)


@router.get("/worlds/{world_id}/promo-battles")
def api_list_battles(
    world_id: str,
    wrestler_id: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Recent promo battles in the world, newest first. Players in the world only."""
    _world(db, world_id)
    require_world_read_access(db, current_user, world_id)
    rows = battles.list_battles(db, world_id, wrestler_id=wrestler_id)
    return {
        "answer_days": battles.ANSWER_DAYS,
        "sways_matches": battles.SWAYS_MATCHES,
        "battles": [battles.describe(db, b, current_user.user_id) for b in rows],
    }


@router.get("/worlds/{world_id}/promo-battles/{battle_id}")
def api_get_battle(
    world_id: str,
    battle_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    _world(db, world_id)
    require_world_read_access(db, current_user, world_id)
    try:
        battle = battles.get_battle(db, world_id, battle_id)
    except ValueError as e:
        raise _fail(db, e) from e
    return battles.describe(db, battle, current_user.user_id)


@router.post("/worlds/{world_id}/promo-battles", status_code=201)
def api_start_battle(
    world_id: str,
    data: StartBattleRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Call out a rival with a written promo. An AI-run rival answers at once."""
    world = _world(db, world_id)
    require_world_write_access(db, current_user, world_id)
    try:
        with llm_policy.world_scope(db, world):
            battle = battles.start_battle(
                db, world, current_user.user_id, data.challenger_wrestler_id,
                data.opponent_wrestler_id, data.content, data.promo_type,
                data.spoken.model_dump() if data.spoken else None,
            )
    except ValueError as e:
        raise _fail(db, e) from e
    db.commit()
    db.refresh(battle)
    return battles.describe(db, battle, current_user.user_id)


@router.post("/worlds/{world_id}/promo-battles/{battle_id}/answer")
def api_answer_battle(
    world_id: str,
    battle_id: str,
    data: AnswerRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Answer a promo aimed at a wrestler you speak for; the judge then settles it."""
    world = _world(db, world_id)
    require_world_write_access(db, current_user, world_id)
    try:
        with llm_policy.world_scope(db, world):
            battle = battles.respond(db, world, current_user.user_id, battle_id, data.content,
                                     data.spoken.model_dump() if data.spoken else None)
    except ValueError as e:
        raise _fail(db, e) from e
    db.commit()
    db.refresh(battle)
    return battles.describe(db, battle, current_user.user_id)
