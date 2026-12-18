"""The booker's assistant: a promoter's questions about their own promotion, answered from the world's records."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_owned_federation_with_world_dep
from api_gateway.security import TokenData, get_current_user
from game_service import booker_assistant, llm_policy
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-assistant"])


class AssistantQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=booker_assistant.MAX_QUESTION)


@router.get("/federations/{federation_id}/assistant")
def api_assistant_history(
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The promoter's recent questions and answers. Its promoter only."""
    world, fed = world_fed
    return {"federation_id": fed.id, "entries": booker_assistant.history(db, world.id, fed.id)}


@router.post("/federations/{federation_id}/assistant")
def api_ask_assistant(
    data: AssistantQuestion,
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Ask a question. The assistant reads the world's records and books nothing."""
    world, fed = world_fed
    try:
        with llm_policy.world_scope(db, world):
            entry = booker_assistant.ask(db, world, fed, data.question, current_user.user_id)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    db.commit()
    return entry


@router.delete("/federations/{federation_id}/assistant")
def api_clear_assistant(
    world_fed: tuple[WorldDB, GameFederationDB] = Depends(require_owned_federation_with_world_dep),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world, fed = world_fed
    booker_assistant.clear(db, world.id, fed.id)
    db.commit()
    return {"federation_id": fed.id, "entries": []}
