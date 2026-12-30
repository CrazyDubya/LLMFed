"""Federation tag team CRUD routes."""

from typing import Any, Callable, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import tag_team_service
from models.game_models import GameFederationDB, GameNarrativeLogDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-tag-teams"])


class CreateTagTeamRequest(BaseModel):
    name: str = Field(min_length=1, max_length=tag_team_service.NAME_MAX)
    wrestler1_id: str = Field(min_length=1)
    wrestler2_id: str = Field(min_length=1)
    team_finisher_name: Optional[str] = Field(default=None, max_length=tag_team_service.FINISHER_MAX)


class UpdateTagTeamRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=tag_team_service.NAME_MAX)
    team_finisher_name: Optional[str] = Field(default=None, max_length=tag_team_service.FINISHER_MAX)


def _fed(db: Session, user: TokenData, federation_id: str, *, write: bool) -> tuple[WorldDB, GameFederationDB]:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    if write:
        require_world_write_access(db, user, fed.world_id, fed.id)
    else:
        require_federation_read_access(db, user, fed.world_id, fed.id)
    return db.get(WorldDB, fed.world_id), fed


def _logger(db: Session, world: WorldDB) -> Callable:
    def log_event(event_type: str, description: str, involved: list = None, importance: int = 4):
        db.add(GameNarrativeLogDB(
            world_id=world.id, game_date=world.current_game_date, tick=world.current_tick,
            event_type=event_type, description=description, involved_entities=involved or [],
            importance=importance,
        ))
    return log_event


def _run(db: Session, fn: Callable[[], Any]) -> Any:
    try:
        result = fn()
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return result


@router.get("/federations/{federation_id}/tag-teams")
def api_list_tag_teams(
    federation_id: str,
    include_inactive: bool = Query(default=False),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """List tag teams on a federation's roster, including name suggestions."""
    world, fed = _fed(db, current_user, federation_id, write=False)
    teams = tag_team_service.list_tag_teams(
        db, world, fed, include_inactive=include_inactive, include_suggestions=True,
    )
    return {"federation_id": fed.id, "teams": teams}


@router.post("/federations/{federation_id}/tag-teams")
def api_create_tag_team(
    federation_id: str,
    data: CreateTagTeamRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Form a new tag team from two contracted wrestlers."""
    world, fed = _fed(db, current_user, federation_id, write=True)
    team = _run(
        db,
        lambda: tag_team_service.create_tag_team(
            db, world, fed,
            name=data.name,
            wrestler1_id=data.wrestler1_id,
            wrestler2_id=data.wrestler2_id,
            team_finisher_name=data.team_finisher_name,
            log_event=_logger(db, world),
        ),
    )
    return {"tag_team": tag_team_service.serialize_tag_team(db, team)}


@router.patch("/federations/{federation_id}/tag-teams/{team_id}")
def api_update_tag_team(
    federation_id: str,
    team_id: str,
    data: UpdateTagTeamRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Rename a tag team or update its team finisher."""
    world, fed = _fed(db, current_user, federation_id, write=True)
    team = _run(
        db,
        lambda: tag_team_service.update_tag_team(
            db, world, fed, team_id, data.model_dump(exclude_unset=True),
        ),
    )
    return {"tag_team": tag_team_service.serialize_tag_team(db, team)}


@router.post("/federations/{federation_id}/tag-teams/{team_id}/disband")
def api_disband_tag_team(
    federation_id: str,
    team_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Disband an active tag team."""
    world, fed = _fed(db, current_user, federation_id, write=True)
    team = _run(
        db,
        lambda: tag_team_service.disband_tag_team(db, world, fed, team_id, log_event=_logger(db, world)),
    )
    return {"tag_team": tag_team_service.serialize_tag_team(db, team)}
