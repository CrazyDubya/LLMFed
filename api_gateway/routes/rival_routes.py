"""Rival promoters: the people behind the AI promotions, talks with them, and invasions."""

from typing import Any, Callable, Dict, List, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy, rival_calls
from game_service import rival_service as rivals
from game_service import season_service
from game_service.snapshot_service import get_world_lock
from game_service.world_service import lock_world_for_tick
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-rivals"])


class TalkRequest(BaseModel):
    approach: str = Field(min_length=1, max_length=20)
    words: Optional[str] = Field(default=None, max_length=3000)


class InvasionRequest(BaseModel):
    show_id: str = Field(min_length=1, max_length=64)
    wrestler_ids: List[str] = Field(default_factory=list, max_length=10)


class ResponseRequest(BaseModel):
    response: str = Field(min_length=1, max_length=20)


class CallAnswer(BaseModel):
    answer: str = Field(min_length=1, max_length=12)


def _mine(db: Session, user: TokenData, world_id: str) -> Tuple[WorldDB, str]:
    """Only a promoter in this world, for their own promotion. Anyone else gets 404."""
    fed = season_service.promoter_federation(db, world_id, user.user_id)
    world = db.get(WorldDB, world_id)
    if not fed or world is None:
        raise HTTPException(status_code=404, detail="World not found")
    require_world_write_access(db, user, world_id, fed)
    return world, fed


def _act(db: Session, world: WorldDB, fed: str, fn: Callable[[], Any]) -> Dict[str, Any]:
    with get_world_lock(world.id):
        try:
            # Share the tick's database lock, including across server workers.
            world = lock_world_for_tick(db, world.id)
            if world is None:
                raise ValueError("World not found")
            with llm_policy.world_scope(db, world):
                rivals.ensure_rivals(db, world)
                fn()
        except ValueError as e:
            db.rollback()
            text = str(e)
            raise HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)
        db.commit()
        result = rivals.view(db, world, fed)
        db.rollback()
        return result


@router.get("/worlds/{world_id}/rivals")
def api_rivals(world_id: str, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    if rivals.ensure_rivals(db, world):
        db.commit()
    return rivals.view(db, world, fed)


@router.post("/worlds/{world_id}/rivals/{rival_id}/talks")
def api_rival_talk(world_id: str, rival_id: str, body: TalkRequest,
                   current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    with get_world_lock(world.id):
        try:
            # Ensure rival promoters exist in a short committed transaction before any LLM call.
            if rivals.promoter(db, rival_id) is None:
                db.rollback()
                locked = lock_world_for_tick(db, world_id)
                if locked is None:
                    raise ValueError("World not found")
                if rivals.ensure_rivals(db, locked):
                    db.commit()
                else:
                    db.rollback()
                world = db.get(WorldDB, world_id)
                if world is None:
                    raise ValueError("World not found")
            with llm_policy.world_scope(db, world):
                plan = rivals.prepare_talk(db, world, fed, rival_id, body.approach, body.words)
                reply, voiced = rivals._voice(
                    plan.person, plan.fed, plan.player_fed, body.approach, body.words,
                    plan.outcome, plan.meaning, plan.grudges,
                )
                # End the read snapshot before acquiring lock_world_for_tick in SQLite WAL mode.
                db.rollback()
                world = lock_world_for_tick(db, world_id)
                if world is None:
                    raise ValueError("World not found")
                rivals.commit_talk(
                    db, world, fed, rival_id, body.approach, body.words,
                    reply=reply, voiced=voiced,
                )
        except ValueError as e:
            db.rollback()
            text = str(e)
            raise HTTPException(status_code=404 if "not found" in text.lower() else 409, detail=text)
        db.commit()
        result = rivals.view(db, world, fed)
        db.rollback()
        return result


@router.post("/worlds/{world_id}/rivals/calls/{call_id}/answer")
def api_answer_call(world_id: str, call_id: str, body: CallAnswer, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Pick up a rival's call: a complaint, an offer or a dare."""
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: rival_calls.answer(db, world, fed, call_id, body.answer))


@router.post("/worlds/{world_id}/rivals/invasions")
def api_plan_invasion(world_id: str, body: InvasionRequest, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: rivals.plan_invasion(db, world, fed, body.show_id, body.wrestler_ids))


@router.post("/worlds/{world_id}/rivals/invasions/{invasion_id}/call-off")
def api_call_off_invasion(world_id: str, invasion_id: str, current_user: TokenData = Depends(get_current_user),
                          db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: rivals.call_off(db, world, fed, invasion_id))


@router.post("/worlds/{world_id}/rivals/invasions/{invasion_id}/response")
def api_answer_invasion(world_id: str, invasion_id: str, body: ResponseRequest,
                        current_user: TokenData = Depends(get_current_user),
                        db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _mine(db, current_user, world_id)
    return _act(db, world, fed, lambda: rivals.respond(db, world, fed, invasion_id, body.response))
