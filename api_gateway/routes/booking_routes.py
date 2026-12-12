"""Booking routes: show creation, card edits, match details and play-by-play."""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    ShowBookingRequest, ShowResponse, ShowSegmentResponse, ShowCardResponse,
    MatchResultResponse, PromoWrestlerSummary,
    MatchBooking, CardReorderRequest, ShowPresetResponse, VenueMarketResponse,
)
from models.game_models import (
    GameFederationDB, ShowDB, MatchDB, ShowPresetDB, ShowSegmentDB,
)
from game_service import commentary_service
from game_service.world_service import get_venue_markets, lock_world_for_tick, require_federation_owner
from game_service.show_service import (
    create_show as svc_create_show, book_match as svc_book_match,
    book_promo_segment as svc_book_promo_segment, get_show_card, get_card_promo_people,
    remove_segment as svc_remove_segment, reorder_card as svc_reorder_card, save_show_preset,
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

def _require_booking_federation(db: Session, user: TokenData, federation_id: str) -> GameFederationDB:
    fed = db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    require_world_write_access(db, user, fed.world_id, federation_id)
    return fed


def _federation_presets(db: Session, federation: GameFederationDB):
    return db.query(ShowPresetDB).filter(
        ShowPresetDB.world_id == federation.world_id, ShowPresetDB.federation_id == federation.id,
    )


@router.get("/federations/{federation_id}/venues", response_model=list[VenueMarketResponse])
def api_list_venue_markets(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    return get_venue_markets(_require_booking_federation(db, current_user, federation_id))


def _get_preset_or_404(db: Session, federation: GameFederationDB, preset_id: str) -> ShowPresetDB:
    preset = _federation_presets(db, federation).filter(ShowPresetDB.id == preset_id).first()
    if preset is None:
        raise HTTPException(status_code=404, detail="Show preset not found")
    return preset


@router.get("/federations/{federation_id}/show-presets", response_model=list[ShowPresetResponse])
def api_list_show_presets(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    fed = _require_booking_federation(db, current_user, federation_id)
    return _federation_presets(db, fed).order_by(ShowPresetDB.name, ShowPresetDB.id).all()


@router.post("/shows/{show_id}/preset", response_model=ShowPresetResponse, status_code=201)
def api_save_show_preset(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    show = _get_show_or_404(db, show_id)
    require_world_write_access(db, current_user, show.world_id, show.federation_id)
    preset = save_show_preset(db, show)
    db.commit()
    return preset


@router.delete("/federations/{federation_id}/show-presets/{preset_id}", status_code=204)
def api_delete_show_preset(
    federation_id: str,
    preset_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    fed = _require_booking_federation(db, current_user, federation_id)
    db.delete(_get_preset_or_404(db, fed, preset_id))
    db.commit()


@router.post("/federations/{federation_id}/shows", response_model=ShowResponse, status_code=201)
def api_create_show(
    federation_id: str,
    data: ShowBookingRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Create a new show for a federation (promoter action)."""
    fed = _require_booking_federation(db, current_user, federation_id)
    if data.show_type == "ppv":
        lock_world_for_tick(db, fed.world_id)
    preset = _get_preset_or_404(db, fed, data.preset_id) if data.preset_id is not None else None
    venue = data.venue or (None if preset is not None and preset.venue is None else "Arena")
    region = preset.region if preset is not None and "region" not in data.model_fields_set else data.region

    try:
        show = svc_create_show(
            db, fed.world_id, federation_id,
            data.name, data.show_type, venue,
            data.capacity, data.game_date, preset=preset, region=region,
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
            slot_id=data.slot_id,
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
    slot_id: Optional[str] = None,
    turn_wrestler_id: Optional[str] = None,
    turn_alignment: Optional[str] = None,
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
            promo_type=promo_type, slot_id=slot_id,
            turn_wrestler_id=turn_wrestler_id, turn_alignment=turn_alignment,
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
    """Get match play-by-play from simulation log, with the booth's commentary.

    Each spot carries ``index``, its position in the full log, which is what a
    commentary line's ``spot_index`` points at. A match the booth hasn't called
    yet is called now from templates (the LLM is only used while the show runs,
    so viewing a match never spends a world's budget).
    """
    match = _get_match_or_404(db, match_id)
    if not match.is_completed:
        raise HTTPException(status_code=400, detail="Match not yet completed")

    commentary = match.commentary
    if not commentary:
        try:
            commentary = commentary_service.ensure_commentary(db, match, allow_llm=False, commit=True)
        except Exception as e:
            db.rollback()
            logger.warning("Commentary failed for match %s: %s", match.id, e)
            commentary = None

    log = [{**entry, "index": i} for i, entry in enumerate(match.simulation_log or [])]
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
        "commentary": commentary,
    }
