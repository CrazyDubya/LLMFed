"""Road agents: hire them, let them go and give them matches to lay out."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, own_promotion
from api_gateway.security import TokenData, get_current_user
from game_service import road_agent_service
from game_service.live_show_service import narrative_logger
from models.game_models import GameFederationDB, ShowDB

router = APIRouter(prefix="/game", tags=["game-road-agents"])


class Hire(BaseModel):
    wrestler_id: str = Field(max_length=64)


class Assignment(BaseModel):
    wrestler_id: Optional[str] = Field(default=None, max_length=64)


def _card(db: Session, fed: GameFederationDB, show_id: Optional[str]) -> Optional[ShowDB]:
    if show_id is None:
        return None
    show = db.get(ShowDB, show_id)
    if show is None or show.federation_id != fed.id:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


@router.get("/federations/{federation_id}/road-agents")
def api_road_agents(federation_id: str, show_id: Optional[str] = None, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Your road agents, who else would take the job, and the matches on one of your cards."""
    world, fed = own_promotion(db, current_user, federation_id)
    return road_agent_service.view(db, world, federation_id, _card(db, fed, show_id))


@router.post("/federations/{federation_id}/road-agents", status_code=201)
def api_hire_road_agent(federation_id: str, body: Hire, show_id: Optional[str] = None,
                        current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Hire a retired wrestler or one of your own veterans."""
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        road_agent_service.hire(db, world, federation_id, body.wrestler_id, narrative_logger(db, world))
    return road_agent_service.view(db, world, federation_id, _card(db, fed, show_id))


@router.delete("/federations/{federation_id}/road-agents/{wrestler_id}")
def api_let_road_agent_go(federation_id: str, wrestler_id: str, show_id: Optional[str] = None,
                          current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Let an agent go."""
    world, fed = own_promotion(db, current_user, federation_id)
    with changing(db):
        road_agent_service.let_go(db, world, federation_id, wrestler_id)
    return road_agent_service.view(db, world, federation_id, _card(db, fed, show_id))


@router.put("/shows/{show_id}/matches/{match_id}/road-agent")
def api_assign_road_agent(show_id: str, match_id: str, body: Assignment, current_user: TokenData = Depends(get_current_user),
                          db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Give a match to an agent, or take it back."""
    show = db.get(ShowDB, show_id)
    if show is None:
        raise HTTPException(status_code=404, detail="Show not found")
    world, _fed = own_promotion(db, current_user, show.federation_id)
    with changing(db):
        road_agent_service.assign(db, show, match_id, body.wrestler_id)
    return road_agent_service.view(db, world, show.federation_id, show)
