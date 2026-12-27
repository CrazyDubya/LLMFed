"""Life after the ring: retired wrestlers who'd come back in another job."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import second_career_service
from game_service.live_show_service import narrative_logger

router = APIRouter(prefix="/game", tags=["game-second-careers"])


class Answer(BaseModel):
    job: Optional[str] = Field(default=None, max_length=30)


@router.get("/federations/{federation_id}/second-careers")
def api_second_careers(federation_id: str, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The retired who'd like to come back to you, and those who did."""
    world, _fed = own_promotion(db, current_user, federation_id)
    return second_career_service.view(db, world, federation_id)


@router.post("/federations/{federation_id}/second-careers/{wrestler_id}")
def api_answer_second_career(federation_id: str, wrestler_id: str, body: Answer, current_user: TokenData = Depends(get_current_user),
                             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Bring them back in one of the jobs they'd take, or say no."""
    world, _fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        second_career_service.answer(db, world, federation_id, wrestler_id, body.job, narrative_logger(db, world))
    return second_career_service.view(db, world, federation_id)
