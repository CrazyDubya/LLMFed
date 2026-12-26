"""Your own star ratings of the matches you've seen."""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import changing, require_world_read_access
from api_gateway.security import TokenData, get_current_user
from game_service import star_rating_service
from models.game_models import MatchDB

router = APIRouter(prefix="/game", tags=["game-star-ratings"])


class Stars(BaseModel):
    stars: Optional[float] = Field(default=None, ge=0, le=5, allow_inf_nan=False)


def _match(db: Session, user: TokenData, match_id: str) -> MatchDB:
    match = db.get(MatchDB, match_id)
    if match is None:
        raise HTTPException(status_code=404, detail="Match not found")
    require_world_read_access(db, user, match.world_id)
    return match


@router.get("/matches/{match_id}/my-stars")
def api_my_stars(match_id: str, current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """What you gave a match, next to what the game gave it."""
    return star_rating_service.of(db, _match(db, current_user, match_id), current_user.user_id)


@router.put("/matches/{match_id}/my-stars")
def api_rate_match(match_id: str, body: Stars, current_user: TokenData = Depends(get_current_user),
                   db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Rate a finished match yourself, or take your rating back."""
    match = _match(db, current_user, match_id)
    with changing(db):
        star_rating_service.rate(db, match, current_user.user_id, body.stars)
    return star_rating_service.of(db, match, current_user.user_id)


@router.get("/worlds/{world_id}/my-stars")
def api_my_star_list(world_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Every match you rated: your favorites, and where you and the game are furthest apart."""
    require_world_read_access(db, current_user, world_id)
    return star_rating_service.view(db, world_id, current_user.user_id)
