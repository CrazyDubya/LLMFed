"""The booker's assistant: a promoter's questions about their own promotion, answered from the world's records."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import booker_assistant, llm_policy
from game_service.world_service import get_federation
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-assistant"])


class AssistantQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=booker_assistant.MAX_QUESTION)


def _office(db: Session, user: TokenData, federation_id: str) -> tuple[WorldDB, GameFederationDB]:
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, user, fed.world_id, federation_id)
    return db.get(WorldDB, fed.world_id), fed


@router.get("/federations/{federation_id}/assistant")
def api_assistant_history(federation_id: str, current_user: TokenData = Depends(get_current_user),
                          db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The promoter's recent questions and answers. Its promoter only."""
    world, fed = _office(db, current_user, federation_id)
    return {"federation_id": fed.id, "entries": booker_assistant.history(db, world.id, fed.id)}


@router.post("/federations/{federation_id}/assistant")
def api_ask_assistant(federation_id: str, data: AssistantQuestion, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Ask a question. The assistant reads the world's records and books nothing."""
    world, fed = _office(db, current_user, federation_id)
    try:
        with llm_policy.world_scope(db, world):
            entry = booker_assistant.ask(db, world, fed, data.question, current_user.user_id)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return entry


@router.delete("/federations/{federation_id}/assistant")
def api_clear_assistant(federation_id: str, current_user: TokenData = Depends(get_current_user),
                        db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    world, fed = _office(db, current_user, federation_id)
    booker_assistant.clear(db, world.id, fed.id)
    db.commit()
    return {"federation_id": fed.id, "entries": []}
