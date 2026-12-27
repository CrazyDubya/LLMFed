"""Tag team names: a promotion's teams with three suggested names each, and renaming a team."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import team_name_service
from models.game_models import GameFederationDB, TagTeamDB

router = APIRouter(prefix="/game", tags=["game-team-names"])


class TeamName(BaseModel):
    name: str = Field(min_length=1, max_length=100)


def _fed(db: Session, federation_id: str) -> GameFederationDB:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    return fed


@router.get("/federations/{federation_id}/tag-teams")
def api_tag_teams(federation_id: str, current_user: TokenData = Depends(get_current_user),
                  db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The promotion's teams (both partners signed) and three name ideas for each."""
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return team_name_service.teams(db, fed.id, fed.world_id)


@router.post("/federations/{federation_id}/tag-teams/{team_id}/name")
def api_rename_team(federation_id: str, team_id: str, data: TeamName,
                    current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Give one of your teams a new name. Their promoter only."""
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    team = db.get(TagTeamDB, team_id)
    if team is None or team.world_id != fed.world_id:
        raise HTTPException(status_code=404, detail="Team not found")
    try:
        team_name_service.rename(db, team, fed.id, data.name)
    except team_name_service.TeamNameError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return {"team_id": team.id, "name": team.name}
