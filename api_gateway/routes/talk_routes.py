"""Backstage talks and incidents: a promoter's word with their wrestlers. Private to that promoter."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import backstage_talk_service as talks
from game_service import incident_service as incidents
from game_service import llm_policy
from game_service.world_service import get_federation, lock_world_for_tick
from models.game_models import BackstageIncidentDB, BackstageTalkDB, GameFederationDB, GameWrestlerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-talks"])

Approach = Literal["praise", "listen", "promise_match", "promise_title_shot", "discuss_contract"]


class TalkRequest(BaseModel):
    wrestler_id: str
    approach: Approach
    words: Optional[str] = Field(default=None, max_length=talks.MAX_WORDS)
    championship_id: Optional[str] = None


class IncidentResponse(BaseModel):
    response: Literal["fine", "suspend", "talk", "storyline"]
    weeks: int = Field(default=2, ge=incidents.SUSPEND_WEEKS[0], le=incidents.SUSPEND_WEEKS[1])


def _federation(db: Session, user: TokenData, federation_id: str) -> GameFederationDB:
    try:
        federation = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, user, federation.world_id, federation_id)
    return federation


@router.get("/federations/{federation_id}/talks")
def api_list_talks(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """The roster to talk with, the federation's titles, and recent talks. Its promoter only."""
    federation = _federation(db, current_user, federation_id)
    world = db.get(WorldDB, federation.world_id)
    recent = db.query(BackstageTalkDB).filter(BackstageTalkDB.federation_id == federation_id).order_by(
        BackstageTalkDB.talk_date.desc(), BackstageTalkDB.created_at.desc(),
    ).limit(30).all()
    return {
        "federation_id": federation_id,
        "game_date": world.current_game_date,
        "cooldown_days": talks.COOLDOWN_DAYS,
        "roster": talks.roster(db, federation),
        "titles": talks.titles(db, federation),
        "talks": [talks.serialize(db, t) for t in recent],
    }


@router.post("/federations/{federation_id}/talks")
def api_talk(
    federation_id: str,
    data: TalkRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Hold a backstage talk. The outcome follows the rules; the reply is the wrestler's voice."""
    federation = _federation(db, current_user, federation_id)
    world_id = federation.world_id
    world = db.get(WorldDB, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    wrestler = db.get(GameWrestlerDB, data.wrestler_id)
    if wrestler is None or wrestler.world_id != world.id:
        raise HTTPException(status_code=404, detail="Wrestler not found")
    try:
        with llm_policy.world_scope(db, world):
            plan = talks.prepare_talk(
                db, federation, wrestler, data.approach, world.current_game_date,
                words=data.words, championship_id=data.championship_id,
            )
            reply, voiced_by_ai = talks._voice(
                db, wrestler, federation, data.approach, plan.words, plan.key, plan.meaning, plan.fill,
            )
            # End the read snapshot before acquiring the write lock so SQLite WAL never
            # attempts a snapshot-upgrade conflict when another world/request wrote.
            db.rollback()
            world = lock_world_for_tick(db, world_id)
            if world is None:
                raise HTTPException(status_code=404, detail="World not found")
            federation = db.get(GameFederationDB, federation_id)
            if federation is None:
                raise HTTPException(status_code=404, detail="Federation not found")
            wrestler = db.get(GameWrestlerDB, data.wrestler_id)
            if wrestler is None or wrestler.world_id != world.id:
                raise HTTPException(status_code=404, detail="Wrestler not found")
            row = talks.commit_talk(
                db, federation, wrestler, data.approach, world.current_game_date,
                words=data.words, championship_id=data.championship_id,
                reply=reply, voiced_by_ai=voiced_by_ai,
            )
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    db.refresh(row)
    return talks.serialize(db, row)


@router.get("/federations/{federation_id}/incidents")
def api_list_incidents(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Trouble in the locker room waiting on the promoter, and how recent trouble was handled. Its promoter only."""
    federation = _federation(db, current_user, federation_id)
    world = db.get(WorldDB, federation.world_id)
    out = incidents.overview(db, federation, world.current_game_date)
    out["enabled"] = incidents.enabled(world)
    return out


@router.post("/incidents/{incident_id}/respond")
def api_respond_to_incident(
    incident_id: str,
    data: IncidentResponse,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """Handle an incident: a fine, a suspension, a talk, or a storyline."""
    row = db.get(BackstageIncidentDB, incident_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Incident not found")
    _federation(db, current_user, row.federation_id)
    world = lock_world_for_tick(db, row.world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    db.refresh(row)
    try:
        incidents.respond(db, row, data.response, world.current_game_date, weeks=data.weeks)
    except ValueError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    db.refresh(row)
    return incidents.serialize(db, row)
