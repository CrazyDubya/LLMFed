from sqlalchemy.ext.asyncio import AsyncSession
"""The booker's assistant: a promoter's questions about their own promotion, answered from the world's records."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import booker_assistant, llm_policy
from game_service.world_service import get_federation
from models.game_models import GameFederationDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-assistant"])


class AssistantQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=booker_assistant.MAX_QUESTION)


async def _office(db: AsyncSession, user: TokenData, federation_id: str) -> tuple[WorldDB, GameFederationDB]:
    try:
        fed = await get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    await require_world_write_access(db, user, fed.world_id, federation_id)
    return await db.get(WorldDB, fed.world_id), fed


@router.get("/federations/{federation_id}/assistant")
async def api_assistant_history(federation_id: str, current_user: TokenData = Depends(get_current_user),
                          db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """The promoter's recent questions and answers. Its promoter only."""
    world, fed = await _office(db, current_user, federation_id)
    return {"federation_id": fed.id, "entries": await booker_assistant.history(db, world.id, fed.id)}


@router.post("/federations/{federation_id}/assistant")
async def api_ask_assistant(federation_id: str, data: AssistantQuestion, current_user: TokenData = Depends(get_current_user),
                      db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    """Ask a question. The assistant reads the world's records and books nothing."""
    world, fed = await _office(db, current_user, federation_id)
    try:
        async with llm_policy.world_scope(db, world):
            entry = await booker_assistant.ask(db, world, fed, data.question, current_user.user_id)
    except ValueError as e:
        await db.rollback()
        raise HTTPException(status_code=400, detail=str(e)) from e
    await db.commit()
    return entry


@router.delete("/federations/{federation_id}/assistant")
async def api_clear_assistant(federation_id: str, current_user: TokenData = Depends(get_current_user),
                        db: AsyncSession = Depends(get_db)) -> Dict[str, Any]:
    world, fed = await _office(db, current_user, federation_id)
    await booker_assistant.clear(db, world.id, fed.id)
    await db.commit()
    return {"federation_id": fed.id, "entries": []}
