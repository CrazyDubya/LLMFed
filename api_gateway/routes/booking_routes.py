"""Booking routes: show creation, card edits, match details and play-by-play."""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    ShowCreate, ShowResponse, ShowSegmentResponse, ShowCardResponse,
    MatchResultResponse, PromoWrestlerSummary,
    MatchBooking, CardReorderRequest,
)
from models.game_models import (
    GameFederationDB, ShowDB, MatchDB, ShowSegmentDB,
)
from game_service.world_service import require_federation_owner
from game_service.show_service import (
    create_show as svc_create_show, book_match as svc_book_match,
    book_promo_segment as svc_book_promo_segment, get_show_card, get_card_promo_people,
    remove_segment as svc_remove_segment, reorder_card as svc_reorder_card,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-booking"])


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


def _get_show_or_404(db: Session, show_id: str) -> ShowDB:
    """Fetch a show by ID or raise a 404."""
    show = db.query(ShowDB).filter(ShowDB.id == show_id).first()
    if not show:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


def _get_match_or_404(db: Session, match_id: str) -> MatchDB:
    """Fetch a match by ID or raise a 404."""
    match = db.query(MatchDB).filter(MatchDB.id == match_id).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")
    return match


def _require_show_owner(db: Session, user_id: str, show: ShowDB):
    """Verify the current user controls the federation that owns this show."""
    try:
        require_federation_owner(db, user_id, show.federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))


# ---------------------------------------------------------------------------
# Show creation
# ---------------------------------------------------------------------------

@router.post("/federations/{federation_id}/shows", response_model=ShowResponse, status_code=201)
def api_create_show(
    federation_id: str,
    data: ShowCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Create a new show for a federation (promoter action)."""
    try:
        require_federation_owner(db, current_user.user_id, federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))

    fed = db.query(GameFederationDB).filter(
        GameFederationDB.id == federation_id
    ).first()

    try:
        show = svc_create_show(
            db, fed.world_id, federation_id,
            data.name, data.show_type, data.venue or "Arena",
            data.capacity, data.game_date,
        )
    except ValueError as e:
        _handle_value_error(e)
    db.commit()
    db.refresh(show)
    return ShowResponse.model_validate(show)


# ---------------------------------------------------------------------------
# Show card
# ---------------------------------------------------------------------------

def _serialize_segments(
    db: Session, show: ShowDB, segments: list[ShowSegmentDB],
) -> list[ShowSegmentResponse]:
    promo_people = get_card_promo_people(db, show.world_id, segments)
    responses = []
    for segment in segments:
        response = ShowSegmentResponse.model_validate(segment)
        people = promo_people.get(segment.promo_id) if segment.segment_type == "promo" else None
        if people:
            speaker, target = people
            response.promo_speaker = PromoWrestlerSummary.model_validate(speaker)
            if target:
                response.promo_target = PromoWrestlerSummary.model_validate(target)
        responses.append(response)
    return responses


@router.get("/shows/{show_id}/card", response_model=ShowCardResponse)
def api_get_show_card(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get the full card for a show."""
    show = _get_show_or_404(db, show_id)

    segments = get_show_card(db, show_id)
    return ShowCardResponse(
        show=ShowResponse.model_validate(show),
        segments=_serialize_segments(db, show, segments),
    )


@router.patch("/shows/{show_id}/card/order", response_model=ShowCardResponse)
def api_reorder_card(
    show_id: str,
    data: CardReorderRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Reorder the segments on a show's card."""
    show = _get_show_or_404(db, show_id)
    _require_show_owner(db, current_user.user_id, show)

    try:
        svc_reorder_card(db, show_id, data.segment_order)
    except ValueError as e:
        _handle_value_error(e)
    db.commit()

    segments = get_show_card(db, show_id)
    return ShowCardResponse(
        show=ShowResponse.model_validate(show),
        segments=_serialize_segments(db, show, segments),
    )


@router.delete("/shows/{show_id}/segments/{segment_id}", status_code=204)
def api_remove_segment(
    show_id: str,
    segment_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Remove a booked segment from an upcoming show."""
    show = _get_show_or_404(db, show_id)
    _require_show_owner(db, current_user.user_id, show)

    try:
        removed = svc_remove_segment(db, show_id, segment_id)
    except ValueError as e:
        _handle_value_error(e)
    if not removed:
        raise HTTPException(status_code=404, detail="Segment not found on this show")

    db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Match booking
# ---------------------------------------------------------------------------

@router.post("/shows/{show_id}/matches", response_model=ShowSegmentResponse, status_code=201)
def api_book_match(
    show_id: str,
    data: MatchBooking,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Book a match on a show."""
    show = _get_show_or_404(db, show_id)
    _require_show_owner(db, current_user.user_id, show)

    try:
        seg = svc_book_match(
            db, show_id, show.world_id,
            wrestler_ids=data.participant_ids,
            match_type=data.match_type.value,
            stipulation=data.stipulation,
            is_title_match=data.is_title_match,
            championship_id=data.championship_id,
            planned_winner_id=data.planned_winner_id,
            planned_finish=data.planned_finish or "pinfall",
            position=data.segment_position,
            planned_duration_minutes=(
                data.planned_duration_minutes
                if "planned_duration_minutes" in data.model_fields_set else None
            ),
        )
        db.commit()
        db.refresh(seg)
        return ShowSegmentResponse.model_validate(seg)
    except ValueError as e:
        _handle_value_error(e)


# ---------------------------------------------------------------------------
# Promo booking
# ---------------------------------------------------------------------------

@router.post("/shows/{show_id}/promos", response_model=ShowSegmentResponse, status_code=201)
def api_book_promo(
    show_id: str,
    wrestler_id: str,
    target_wrestler_id: Optional[str] = None,
    promo_type: str = "in_ring",
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Book a promo segment on a show."""
    show = _get_show_or_404(db, show_id)
    _require_show_owner(db, current_user.user_id, show)
    try:
        seg = svc_book_promo_segment(
            db, show_id, world_id=show.world_id,
            wrestler_id=wrestler_id,
            target_wrestler_id=target_wrestler_id,
            promo_type=promo_type,
        )
        db.commit()
        db.refresh(seg)
        return _serialize_segments(db, show, [seg])[0]
    except ValueError as e:
        _handle_value_error(e)


# ---------------------------------------------------------------------------
# Match details
# ---------------------------------------------------------------------------

@router.get("/matches/{match_id}", response_model=MatchResultResponse)
def api_get_match(
    match_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get match result details."""
    match = _get_match_or_404(db, match_id)
    return MatchResultResponse.model_validate(match)


# ---------------------------------------------------------------------------
# Match play-by-play
# ---------------------------------------------------------------------------

@router.get("/matches/{match_id}/play-by-play")
def api_get_play_by_play(
    match_id: str,
    highlights_only: bool = False,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get match play-by-play from simulation log."""
    match = _get_match_or_404(db, match_id)
    if not match.is_completed:
        raise HTTPException(status_code=400, detail="Match not yet completed")

    log = match.simulation_log or []
    if highlights_only:
        log = [entry for entry in log if entry.get("highlight_tier", 1) >= 2]

    return {
        "match_id": match.id,
        "winner_id": match.winner_id,
        "finish_type": match.finish_type,
        "finish_description": match.finish_description,
        "match_rating": match.match_rating,
        "crowd_heat": match.crowd_heat,
        "duration_minutes": match.duration_minutes,
        "spots": log,
    }
