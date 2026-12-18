"""Authenticated endpoints for AI Creative Direction: wrestler voices, backstories,
career memories, and federation commentary booth personas.
"""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import (
    require_federation_read_access,
    require_world_read_access,
    require_world_write_access,
)
from api_gateway.security import TokenData, get_current_user
from game_service import creative_direction_service as cds
from game_service import invite_service, turn_service
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB

router = APIRouter(prefix="/game", tags=["game-creative-direction"])


class VoiceStyleUpdate(BaseModel):
    vocabulary: Optional[str] = Field(default=None, max_length=40)
    cadence: Optional[str] = Field(default=None, max_length=40)
    promo_tempo: Optional[str] = Field(default=None, max_length=40)
    speech_patterns: Optional[List[str]] = None
    catchphrases: Optional[List[str]] = None


class BackstoryUpdate(BaseModel):
    origin_story: Optional[str] = Field(default=None, max_length=800)
    family_situation: Optional[str] = Field(default=None, max_length=50)
    pre_wrestling_career: Optional[str] = Field(default=None, max_length=100)
    wrestling_motivation: Optional[str] = Field(default=None, max_length=50)
    personal_struggles: Optional[List[str]] = None


class MemoryUpdate(BaseModel):
    summary: str = Field(..., min_length=1, max_length=600)


class MemoryCreate(BaseModel):
    tier: int = Field(default=1, ge=1, le=2)
    period_start: str = Field(..., min_length=7, max_length=10)
    period_end: str = Field(..., min_length=7, max_length=10)
    summary: str = Field(..., min_length=1, max_length=600)


class AnnouncerPersona(BaseModel):
    name: str = Field(..., min_length=1, max_length=60)
    style: str = Field(..., min_length=1, max_length=30)
    bio: Optional[str] = Field(default=None, max_length=240)


class ColorAnnouncerPersona(AnnouncerPersona):
    lean: str = Field(..., min_length=1, max_length=10)


class CommentaryBoothUpdate(BaseModel):
    pbp: AnnouncerPersona
    color: ColorAnnouncerPersona


def _require_wrestler_direction_access(
    db: Session, user: TokenData, world_id: str, wrestler_id: str,
) -> None:
    """Allow world host, owning federation promoter, controlling wrestler player, or admin."""
    require_world_write_access(db, user, world_id)
    if user.role == "admin":
        return

    wrestler = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.id == wrestler_id,
        GameWrestlerDB.world_id == world_id,
    ).first()
    if wrestler is None:
        raise HTTPException(status_code=404, detail="Wrestler not found")

    world = db.get(WorldDB, world_id)
    if world is not None and (not turn_service.is_shared(world) or invite_service.is_host(world, user.user_id)):
        return

    player = db.query(PlayerDB).filter(
        PlayerDB.user_id == user.user_id,
        PlayerDB.world_id == world_id,
        PlayerDB.is_active == True,
    ).first()
    if player is None:
        raise HTTPException(status_code=403, detail="Not a member of this world")

    if player.wrestler_id == wrestler_id:
        return

    if player.federation_id:
        contract = db.query(ContractDB).filter(
            ContractDB.wrestler_id == wrestler_id,
            ContractDB.federation_id == player.federation_id,
            ContractDB.status == "active",
        ).first()
        if contract is not None:
            return

    raise HTTPException(
        status_code=403,
        detail="Only the world host or the wrestler's promoter can edit creative direction.",
    )


@router.get("/worlds/{world_id}/wrestlers/{wrestler_id}/creative-direction")
def api_get_wrestler_creative_direction(
    world_id: str,
    wrestler_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    require_world_read_access(db, current_user, world_id)
    try:
        return cds.get_wrestler_creative_direction(db, world_id, wrestler_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/worlds/{world_id}/wrestlers/{wrestler_id}/voice-style")
def api_update_wrestler_voice_style(
    world_id: str,
    wrestler_id: str,
    data: VoiceStyleUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    _require_wrestler_direction_access(db, current_user, world_id, wrestler_id)
    try:
        result = cds.update_wrestler_voice_style(
            db,
            world_id,
            wrestler_id,
            vocabulary=data.vocabulary,
            cadence=data.cadence,
            promo_tempo=data.promo_tempo,
            speech_patterns=data.speech_patterns,
            catchphrases=data.catchphrases,
        )
        db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/worlds/{world_id}/wrestlers/{wrestler_id}/backstory")
def api_update_wrestler_backstory(
    world_id: str,
    wrestler_id: str,
    data: BackstoryUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    _require_wrestler_direction_access(db, current_user, world_id, wrestler_id)
    try:
        result = cds.update_wrestler_backstory(
            db,
            world_id,
            wrestler_id,
            origin_story=data.origin_story,
            family_situation=data.family_situation,
            pre_wrestling_career=data.pre_wrestling_career,
            wrestling_motivation=data.wrestling_motivation,
            personal_struggles=data.personal_struggles,
        )
        db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.put("/worlds/{world_id}/wrestlers/{wrestler_id}/memories/{memory_id}")
def api_update_wrestler_memory(
    world_id: str,
    wrestler_id: str,
    memory_id: str,
    data: MemoryUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    _require_wrestler_direction_access(db, current_user, world_id, wrestler_id)
    try:
        result = cds.update_wrestler_memory(db, world_id, wrestler_id, memory_id, data.summary)
        db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=404 if "not found" in str(e).lower() else 422, detail=str(e))


@router.post("/worlds/{world_id}/wrestlers/{wrestler_id}/memories")
def api_create_wrestler_memory(
    world_id: str,
    wrestler_id: str,
    data: MemoryCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    _require_wrestler_direction_access(db, current_user, world_id, wrestler_id)
    world = db.get(WorldDB, world_id)
    try:
        result = cds.create_wrestler_memory(
            db,
            world_id,
            wrestler_id,
            tier=data.tier,
            period_start=data.period_start,
            period_end=data.period_end,
            summary=data.summary,
            created_date=world.current_game_date if world else None,
        )
        db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("/federations/{federation_id}/commentary-booth")
def api_get_commentary_booth(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_federation_read_access(db, current_user, fed.world_id, fed.id)
    result = cds.get_commentary_booth(db, fed)
    db.commit()
    return result


@router.put("/federations/{federation_id}/commentary-booth")
def api_update_commentary_booth(
    federation_id: str,
    data: CommentaryBoothUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_world_write_access(db, current_user, fed.world_id, federation_id=fed.id)
    try:
        result = cds.update_commentary_booth(
            db,
            fed,
            pbp_name=data.pbp.name,
            pbp_style=data.pbp.style,
            pbp_bio=data.pbp.bio,
            color_name=data.color.name,
            color_style=data.color.style,
            color_lean=data.color.lean,
            color_bio=data.color.bio,
        )
        db.commit()
        return result
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
