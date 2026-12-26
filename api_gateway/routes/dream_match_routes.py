"""Dream matches: exhibitions between wrestlers from any of your worlds or checkpoints. Never canon."""

from typing import Any, Dict, List, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import TokenData, get_current_user
from game_service import dream_match_service as dreams
from game_service.world_service import get_player_for_user
from models.game_models import DreamMatchDB

router = APIRouter(prefix="/game/worlds", tags=["dream-matches"])

Format = Literal["singles", "triple_threat", "fatal_four_way", "tag_team", "i_quit", "last_man_standing", "cage"]


class DreamPick(BaseModel):
    source: str = Field(..., max_length=80, description="world:<id> for a world now, snapshot:<id> for a checkpoint")
    wrestler_id: str = Field(..., max_length=80)


class DreamMatchRequest(BaseModel):
    match_type: Format = "singles"
    entrants: List[DreamPick] = Field(default_factory=list, max_length=4)


class SupercardRequest(BaseModel):
    matches: List[DreamMatchRequest] = Field(max_length=dreams.CARD_MAX, description="Opener first, main event last")


def _require_player(db: Session, user_id: str, world_id: str) -> None:
    try:
        get_player_for_user(db, user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="No player in this world")


@router.get("/{world_id}/dream-matches")
def api_dream_matches(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Where you can pick wrestlers from, the formats, and the dream matches you've run from this world."""
    _require_player(db, current_user.user_id, world_id)
    return {
        "formats": [{"key": k, "label": f["label"], "size": f["sizes"][0]} for k, f in dreams.FORMATS.items()],
        "sources": dreams.sources(db, current_user.user_id, world_id),
        "history": dreams.history(db, current_user.user_id, world_id),
    }


@router.get("/{world_id}/dream-matches/roster")
def api_dream_roster(
    world_id: str,
    source: str = Query(..., max_length=80),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The wrestlers in one of your worlds now, or in one of its checkpoints."""
    _require_player(db, current_user.user_id, world_id)
    try:
        return dreams.roster(db, current_user.user_id, source)
    except LookupError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/{world_id}/dream-matches")
def api_run_dream_match(
    world_id: str,
    data: DreamMatchRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Run an exhibition. Nothing in any world changes."""
    _require_player(db, current_user.user_id, world_id)
    try:
        row = dreams.run(db, current_user.user_id, world_id, data.match_type,
                         [p.model_dump() for p in data.entrants])
    except LookupError as e:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    db.commit()
    db.refresh(row)
    return dreams.serialize(row)


@router.post("/{world_id}/dream-supercards")
def api_run_supercard(
    world_id: str,
    data: SupercardRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Run a whole card of dream matches: every result, the show rating and the crowd. Nothing in any world changes."""
    _require_player(db, current_user.user_id, world_id)
    try:
        result = dreams.run_card(db, current_user.user_id, world_id, [m.model_dump() for m in data.matches])
    except LookupError as e:
        db.rollback()
        raise HTTPException(status_code=403, detail=str(e))
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    db.commit()
    return result


@router.get("/{world_id}/dream-matches/{dream_id}")
def api_dream_match(
    world_id: str,
    dream_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """One dream match, move by move. Only the person who ran it."""
    _require_player(db, current_user.user_id, world_id)
    row = db.get(DreamMatchDB, dream_id)
    if row is None or row.world_id != world_id or row.user_id != current_user.user_id:
        raise HTTPException(status_code=404, detail="Dream match not found")
    return dreams.serialize(row)
