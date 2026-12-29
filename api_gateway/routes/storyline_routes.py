"""Storyline routes: storyline CRUD, advancement."""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import (
    require_federation_write_access,
    require_world_write_access,
    require_wrestlers_in_federation,
)
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    StorylineCreate, StorylineAdvance, StorylineResponse, FeudStoryResponse,
)
from models.game_models import (
    GameWrestlerDB, StorylineDB, StorylineParticipantDB, ContractDB,
)
from game_service import llm_policy, lookups
from game_service.world_service import get_world

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-storyline"])


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


def _wrestler_names(db: Session, wrestler_ids: List[str]) -> dict:
    """Batch-fetch wrestler names, avoiding a query per participant."""
    if not wrestler_ids:
        return {}
    rows = db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(set(wrestler_ids))).all()
    return {w.id: w.name for w in rows}


def _storyline_response(storyline: StorylineDB, participants: list, today: Optional[str] = None) -> StorylineResponse:
    from game_service import respect_service
    offer = respect_service.offer(storyline, today) if today else None
    return StorylineResponse(
        id=storyline.id,
        world_id=storyline.world_id,
        federation_id=storyline.federation_id,
        name=storyline.name,
        storyline_type=storyline.storyline_type,
        status=storyline.status,
        description=storyline.description,
        heat=storyline.heat,
        start_date=storyline.start_date,
        end_date=storyline.end_date,
        planned_blowoff=storyline.planned_blowoff,
        resolution=storyline.planned_blowoff if storyline.status == "resolved" else None,
        blowoff=(storyline.ai_notes or {}).get("blowoff"),
        handshake=(storyline.ai_notes or {}).get("handshake"),
        handshake_until=offer["until"] if offer else None,
        participants=participants,
    )


def _require_storyline_write_access(
    db: Session,
    user: TokenData,
    storyline: StorylineDB,
    parts: Optional[list] = None,
) -> Optional[str]:
    """Require write access to a storyline and return the scoped federation ID (None for unscoped admin)."""
    if storyline.federation_id:
        return require_federation_write_access(
            db, user, storyline.world_id, storyline.federation_id,
        )
    if user.role == "admin":
        return None
    caller_fed_id = require_federation_write_access(
        db, user, storyline.world_id, None, allow_default=True,
    )
    if parts is None:
        parts = db.query(StorylineParticipantDB).filter_by(storyline_id=storyline.id).all()
    if not parts:
        raise HTTPException(
            status_code=403,
            detail="Only an admin can modify an unscoped storyline with no participants",
        )
    require_wrestlers_in_federation(
        db, user, storyline.world_id, caller_fed_id,
        [p.wrestler_id for p in parts],
    )
    return caller_fed_id


def _can_edit_storyline(db: Session, user: TokenData, storyline: StorylineDB) -> bool:
    """Whether the current user has write access to mutate this storyline."""
    try:
        _require_storyline_write_access(db, user, storyline)
        return True
    except HTTPException:
        return False


# ---------------------------------------------------------------------------
# Storylines
# ---------------------------------------------------------------------------

@router.get("/storylines/{storyline_id}/story", response_model=FeudStoryResponse)
def api_storyline_story(
    storyline_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """A feud told in order: how it started, the matches, promos and angles, and how it ended."""
    from game_service import feud_story
    storyline = db.get(StorylineDB, storyline_id)
    if storyline is None:
        raise HTTPException(status_code=404, detail="Storyline not found")
    payload = feud_story.story(db, storyline)
    payload["can_edit"] = _can_edit_storyline(db, current_user, storyline)
    return payload


@router.get("/worlds/{world_id}/storylines", response_model=List[StorylineResponse])
def api_list_storylines(
    world_id: str,
    status: Optional[str] = None,
    federation_id: Optional[str] = None,
    limit: int = Query(100, ge=1, le=500),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List storylines in a world."""
    query = db.query(StorylineDB).filter(StorylineDB.world_id == world_id)
    if status:
        query = query.filter(StorylineDB.status == status)
    if federation_id:
        query = query.filter(StorylineDB.federation_id == federation_id)
    storylines = query.order_by(StorylineDB.heat.desc()).limit(limit).all()
    # The world's date only matters for a feud a handshake could still follow; read it only then.
    today = None
    if any(sl.status == "resolved" and (sl.ai_notes or {}).get("blowoff") and not (sl.ai_notes or {}).get("handshake")
           for sl in storylines):
        from models.game_models import WorldDB
        world = db.get(WorldDB, world_id)
        today = world.current_game_date if world else None

    storyline_ids = [sl.id for sl in storylines]
    parts_by_storyline: dict = {}
    if storyline_ids:
        all_parts = db.query(StorylineParticipantDB).filter(
            StorylineParticipantDB.storyline_id.in_(storyline_ids)
        ).all()
        for p in all_parts:
            parts_by_storyline.setdefault(p.storyline_id, []).append(p)
        names = _wrestler_names(db, [p.wrestler_id for p in all_parts])
    else:
        names = {}

    results = []
    for sl in storylines:
        participants = [
            {
                "wrestler_id": p.wrestler_id,
                "wrestler_name": names.get(p.wrestler_id, "Unknown"),
                "role": p.role,
            }
            for p in parts_by_storyline.get(sl.id, [])
        ]
        results.append(_storyline_response(sl, participants, today))
    return results


@router.post("/worlds/{world_id}/storylines", response_model=StorylineResponse, status_code=201)
def api_create_storyline(
    world_id: str,
    data: StorylineCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Promoter creates a storyline between wrestlers."""
    from game_service.storyline_service import (
        create_storyline as sl_create,
        normalize_storyline_type,
        validate_storyline_wrestler_ids,
    )
    try:
        world = get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    federation_id = data.federation_id
    if not federation_id and data.wrestler_ids:
        contract = db.query(ContractDB).filter_by(
            wrestler_id=data.wrestler_ids[0], world_id=world_id, status="active"
        ).first()
        federation_id = contract.federation_id if contract else None

    resolved_federation_id = require_federation_write_access(
        db, current_user, world_id, federation_id, allow_default=True,
    )

    try:
        participant_ids = validate_storyline_wrestler_ids(data.wrestler_ids)
    except ValueError as e:
        _handle_value_error(e)

    found_count = db.query(GameWrestlerDB.id).filter(
        GameWrestlerDB.world_id == world_id,
        GameWrestlerDB.id.in_(participant_ids),
    ).count() if participant_ids else 0
    if found_count != len(participant_ids):
        raise HTTPException(status_code=400, detail="Wrestler not found in this world")

    require_wrestlers_in_federation(
        db, current_user, world_id, resolved_federation_id, data.wrestler_ids,
    )

    from game_service import respect_service
    if len(data.wrestler_ids) >= 2:
        truce = respect_service.at_peace(db, data.wrestler_ids[0], data.wrestler_ids[1], world.current_game_date)
        if truce:
            raise HTTPException(status_code=409, detail=(
                f"They shook hands after their last feud; no new feud between them until {truce}."))

    try:
        normalized_type = normalize_storyline_type(data.storyline_type, strict=True)
        with llm_policy.world_scope(db, world):
            storyline = sl_create(
                db, world_id, resolved_federation_id,
                wrestler_ids=data.wrestler_ids,
                storyline_type=normalized_type,
                name=data.name,
                description=data.description,
                game_date=world.current_game_date,
            )
        db.commit()
        names = _wrestler_names(db, data.wrestler_ids)
        roles = ["protagonist", "antagonist"] + ["ally"] * max(0, len(data.wrestler_ids) - 2)
        participants = [
            {"wrestler_id": wid, "wrestler_name": names.get(wid, "Unknown"), "role": role}
            for wid, role in zip(data.wrestler_ids, roles)
        ]
        return _storyline_response(storyline, participants)
    except ValueError as e:
        _handle_value_error(e)


@router.patch("/storylines/{storyline_id}", response_model=StorylineResponse)
def api_advance_storyline(
    storyline_id: str,
    data: StorylineAdvance,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Edit a storyline, advance its status, boost its heat, or resolve it."""
    from game_service.storyline_service import (
        update_storyline as sl_update,
        validate_storyline_wrestler_ids,
    )

    storyline = lookups.by_id(db, StorylineDB, storyline_id)
    if not storyline:
        raise HTTPException(status_code=404, detail="Storyline not found")
    parts = db.query(StorylineParticipantDB).filter_by(storyline_id=storyline_id).all()
    effective_federation_id = _require_storyline_write_access(db, current_user, storyline, parts)

    if data.participants is not None:
        raw_participant_ids = [
            p if isinstance(p, str) else p.wrestler_id
            for p in data.participants
        ]
        try:
            participant_ids = validate_storyline_wrestler_ids(raw_participant_ids)
        except ValueError as e:
            _handle_value_error(e)

        found_count = db.query(GameWrestlerDB.id).filter(
            GameWrestlerDB.world_id == storyline.world_id,
            GameWrestlerDB.id.in_(participant_ids),
        ).count() if participant_ids else 0
        if found_count != len(participant_ids):
            raise HTTPException(status_code=400, detail="Wrestler not found in this world")

        require_wrestlers_in_federation(
            db, current_user, storyline.world_id, effective_federation_id, participant_ids,
        )

    try:
        world = get_world(db, storyline.world_id)
    except ValueError:
        world = None

    try:
        sl_update(
            db,
            storyline,
            status=data.status,
            heat_boost=data.heat_boost,
            name=data.name,
            description=data.description,
            storyline_type=data.storyline_type,
            planned_blowoff=data.planned_blowoff,
            resolution=data.resolution,
            participants=data.participants,
            game_date=world.current_game_date if world else None,
            tick=world.current_tick if world else 0,
        )
        db.commit()
    except ValueError as e:
        db.rollback()
        _handle_value_error(e)

    db.refresh(storyline)
    parts = db.query(StorylineParticipantDB).filter_by(storyline_id=storyline_id).all()
    names = _wrestler_names(db, [p.wrestler_id for p in parts])
    participants = [
        {"wrestler_id": p.wrestler_id, "wrestler_name": names.get(p.wrestler_id, "Unknown"), "role": p.role}
        for p in parts
    ]
    return _storyline_response(storyline, participants)


@router.post("/federations/{federation_id}/storylines/{storyline_id}/handshake")
def api_respect_handshake(federation_id: str, storyline_id: str,
                          current_user: TokenData = Depends(get_current_user),
                          db: Session = Depends(get_db_sync)):
    """After a feud's blowoff, the two shake hands: both gain popularity, and no new feud for 60 days."""
    from game_service import respect_service
    from game_service.world_service import get_federation
    try:
        fed = get_federation(db, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    require_world_write_access(db, current_user, fed.world_id, fed.id)
    try:
        result = respect_service.shake(db, fed.id, storyline_id)
    except respect_service.HandshakeError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return result
