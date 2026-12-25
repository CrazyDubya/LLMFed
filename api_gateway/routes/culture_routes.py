"""How the promoter runs things: locker room culture, the kayfabe policy and their own persona."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_federation_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import culture_service, kayfabe_service, promoter_persona_service
from game_service.world_service import get_federation
from models.game_models import WorldDB

router = APIRouter(prefix="/game", tags=["game-culture"])


class CultureChoice(BaseModel):
    culture: str = Field(min_length=1, max_length=12)


class KayfabeChoice(BaseModel):
    strictness: Optional[Literal["loose", "middle", "strict"]] = None
    worked_shoots: Optional[bool] = None
    social: Optional[Literal["strict_kayfabe", "guided", "free"]] = None


class PersonaChoice(BaseModel):
    style: Literal["shark", "old_school", "showman", "upstart"]
    name: Optional[str] = Field(default=None, max_length=promoter_persona_service.NAME_MAX)


def _fed(db: Session, federation_id: str):
    try:
        return get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/federations/{federation_id}/locker-culture")
def api_locker_culture(federation_id: str, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return culture_service.describe(fed)


@router.put("/federations/{federation_id}/locker-culture")
def api_set_locker_culture(federation_id: str, data: CultureChoice,
                           current_user: TokenData = Depends(get_current_user),
                           db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        culture_service.set_culture(fed, data.culture)
    except culture_service.CultureError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return culture_service.describe(fed)


@router.get("/federations/{federation_id}/kayfabe")
def api_kayfabe(federation_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """How strictly the promotion's people stay in character, and what each choice does."""
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return kayfabe_service.describe(fed)


@router.put("/federations/{federation_id}/kayfabe")
def api_set_kayfabe(federation_id: str, data: KayfabeChoice, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Change one or more of the settings; the ones left out stay as they are."""
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    kayfabe_service.set_policy(fed, data.strictness, data.worked_shoots, data.social)
    db.commit()
    return kayfabe_service.describe(fed)


@router.get("/federations/{federation_id}/persona")
def api_persona(federation_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The kind of promoter you are, and what each kind changes."""
    fed = _fed(db, federation_id)
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    return promoter_persona_service.describe(db, fed, db.get(WorldDB, fed.world_id).current_game_date)


@router.put("/federations/{federation_id}/persona")
def api_set_persona(federation_id: str, data: PersonaChoice, current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Pick a persona or change your name. The kind can change once a season."""
    fed = _fed(db, federation_id)
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    today = db.get(WorldDB, fed.world_id).current_game_date
    try:
        promoter_persona_service.set_persona(fed, today, data.style, data.name)
    except promoter_persona_service.PersonaError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return promoter_persona_service.describe(db, fed, today)
