"""Booking routes: show creation, card edits, match details and play-by-play."""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Response, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import (
    can_read_federation, can_read_world, require_host_if_shared, require_world_read_access, require_world_write_access,
)
from api_gateway.security import get_current_user, TokenData
from api_gateway.show_views import show_view
from models.game_schemas import (
    ShowBookingRequest, ShowResponse, ShowSegmentResponse, ShowCardResponse,
    MatchResultResponse, ShowMatchResult, PromoWrestlerSummary, AngleBookingRequest, SegmentUpdateRequest,
    MatchBooking, CardReorderRequest, ShowPresetResponse, JointShowInfo, JointShowSide, VenueMarketResponse,
)
from models.game_models import (
    GameFederationDB, GameWrestlerDB, ShowDB, MatchDB, ShowPresetDB, ShowSegmentDB, UserDB, WorldDB,
)
from game_service import guest_call_service, llm_policy, lookups, referee_service, revoice_service, star_rating_service
from game_service import brand_service, clash_service, clause_service, commentary_service, promoter_deal_service
from game_service import (
    cinematic_service, interference_service, kickoff_service, show_storytelling, stakes_service,
    unification_service,
)
from game_service.world_service import get_venue_markets, lock_world_for_tick, require_federation_owner
from game_service.show_service import (
    create_show as svc_create_show, book_match as svc_book_match,
    book_promo_segment as svc_book_promo_segment, book_angle_segment as svc_book_angle_segment, get_show_card, get_card_promo_people,
    remove_segment as svc_remove_segment, reorder_card as svc_reorder_card, save_show_preset,
    update_segment as svc_update_segment,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-booking"])


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


def _get_show_or_404(db: Session, show_id: str) -> ShowDB:
    """Fetch a show by ID or raise a 404."""
    show = lookups.by_id(db, ShowDB, show_id)
    if not show:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


def _get_match_or_404(db: Session, match_id: str) -> MatchDB:
    """Fetch a match by ID or raise a 404."""
    match = lookups.by_id(db, MatchDB, match_id)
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


def _booking_side(db: Session, user_id: str, show: ShowDB) -> str:
    """The promotion this user books for on this show: the host, or the guest of a joint supershow."""
    try:
        require_federation_owner(db, user_id, show.federation_id)
        return show.federation_id
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        deal = promoter_deal_service.joint_deal(db, show.id)
        guest_id = (deal.terms or {}).get("guest_federation_id") if deal else None
        if guest_id:
            try:
                require_federation_owner(db, user_id, guest_id)
                return guest_id
            except (ValueError, PermissionError):
                pass
        raise HTTPException(status_code=403, detail=str(e))


def _make_room(db: Session, show: ShowDB, side: str) -> bool:
    """Check this side's half of a joint card has room. True when the show is joint."""
    if promoter_deal_service.joint_deal(db, show.id) is None:
        return False
    try:
        promoter_deal_service.booking_room(db, show, side)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return True


def _joint_info(db: Session, show: ShowDB) -> Optional[JointShowInfo]:
    deal = promoter_deal_service.joint_deal(db, show.id)
    if deal is None:
        return None
    terms = deal.terms or {}
    sides = {}
    for key in ("host_federation_id", "guest_federation_id"):
        fed = db.get(GameFederationDB, terms.get(key))
        sides[key] = JointShowSide(federation_id=terms.get(key), name=fed.name if fed else "")
    return JointShowInfo(
        deal_id=deal.id, host=sides["host_federation_id"], guest=sides["guest_federation_id"],
        guest_share=terms.get("guest_share") or 50,
        segments_each=terms.get("segments_each") or promoter_deal_service.DEFAULT_SEGMENTS_EACH,
    )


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
    fed = _require_booking_federation(db, current_user, federation_id)
    world = db.get(WorldDB, fed.world_id)
    return get_venue_markets(fed, db, world.current_game_date if world else None)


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
    if data.brand_id is not None and not any(b.id == data.brand_id for b in brand_service.brands(db, fed.id)):
        raise HTTPException(status_code=404, detail="Brand not found")
    venue = data.venue or (None if preset is not None and preset.venue is None else "Arena")
    region = preset.region if preset is not None and "region" not in data.model_fields_set else data.region

    try:
        show = svc_create_show(
            db, fed.world_id, federation_id,
            data.name, data.show_type, venue,
            data.capacity, data.game_date, preset=preset, region=region, brand_id=data.brand_id,
        )
    except ValueError as e:
        _handle_value_error(e)
    db.commit()
    db.refresh(show)
    clash = clash_service.warning(db, show)
    return ShowResponse.model_validate(show).model_copy(
        update={"clash_warning": clash["message"] if clash else None})


# ---------------------------------------------------------------------------
# Show card
# ---------------------------------------------------------------------------

def _serialize_segments(
    db: Session, show: ShowDB, segments: list[ShowSegmentDB], *, can_book: bool = True,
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
        if segment.match is not None:
            response.match_type = segment.match.match_type
            response.stipulation = segment.match.stipulation
            response.is_title_match = bool(segment.match.is_title_match)
            response.championship_id = segment.match.championship_id
            if can_book or segment.match.is_completed:
                response.planned_finish = segment.match.finish_type
                response.planned_winner_id = segment.match.winner_id
        if segment.angle:
            _fill_angle_cast(db, segment, response, can_book=can_book)
        responses.append(response)
    return responses


def _fill_angle_cast(db: Session, segment: ShowSegmentDB, response: ShowSegmentResponse,
                     *, can_book: bool = True) -> None:
    angle = segment.angle or {}
    response.angle_kind = angle.get("kind")
    surprise = angle.get("surprise")
    if surprise:
        if not surprise.get("revealed") and not can_book:
            return  # nobody outside the promotion sees who it is before the show
        response.surprise_type = surprise.get("type")
        response.surprise_leaked = bool(surprise.get("leaked_by"))
        response.surprise_pop = surprise.get("pop")
    if can_book:
        response.partners = angle.get("partners") or []
        response.against = angle.get("against") or []
        response.ends = angle.get("ends")
    for key, field in (("wrestler_id", "promo_speaker"), ("target_wrestler_id", "promo_target")):
        wrestler = db.get(GameWrestlerDB, angle[key]) if angle.get(key) else None
        if wrestler is not None:
            setattr(response, field, PromoWrestlerSummary.model_validate(wrestler))


@router.get("/shows/{show_id}/card", response_model=ShowCardResponse)
def api_get_show_card(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get the full card for a show."""
    show = _get_show_or_404(db, show_id)
    require_world_read_access(db, current_user, show.world_id, allow_spectator=True)

    segments = get_show_card(db, show_id)
    story = show_storytelling.show_storytelling(db, show)
    show_money = can_read_federation(db, current_user, show.world_id, show.federation_id)
    show_resp = show_view(show, show_money)
    show_resp.quarter_hours = story["quarter_hours"]
    return ShowCardResponse(
        show=show_resp,
        segments=_serialize_segments(db, show, segments, can_book=_can_book(db, current_user.user_id, show)),
        joint=_joint_info(db, show),
        house_report=story["house_report"],
        hype=story["hype"],
        **_brand_fields(db, show),
    )


def _can_book(db: Session, user_id: str, show: ShowDB) -> bool:
    try:
        _booking_side(db, user_id, show)
        return True
    except HTTPException:
        return False


def _brand_fields(db: Session, show: ShowDB) -> dict:
    if not show.brand_id:
        return {}
    brand = next((b for b in brand_service.brands(db, show.federation_id) if b.id == show.brand_id), None)
    if brand is None:
        return {}
    return {"brand_name": brand.name, "brand_wrestler_ids": sorted(brand_service.show_roster_ids(db, show) or ())}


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
        joint=_joint_info(db, show),
    )


@router.patch("/shows/{show_id}/segments/{segment_id}", response_model=ShowSegmentResponse)
def api_update_segment(
    show_id: str,
    segment_id: str,
    data: SegmentUpdateRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Update an uncompleted match, promo, or angle segment in place."""
    show = _get_show_or_404(db, show_id)
    side = _booking_side(db, current_user.user_id, show)
    segment = db.query(ShowSegmentDB).filter_by(show_id=show_id, id=segment_id).first()
    if segment is not None and promoter_deal_service.joint_deal(db, show.id) is not None:
        booked_by = segment.booked_by_federation_id or show.federation_id
        if booked_by != side:
            raise HTTPException(status_code=403, detail="That segment is on the other promoter's half of the card.")
    elif side != show.federation_id:
        raise HTTPException(status_code=403, detail="You do not control this federation")

    try:
        updated = svc_update_segment(
            db, show_id, segment_id,
            data.model_dump(include=data.model_fields_set),
            fields_set=data.model_fields_set,
            title_federation_id=side,
        )
    except ValueError as e:
        db.rollback()
        _handle_value_error(e)
    if updated is None:
        raise HTTPException(status_code=404, detail="Segment not found on this show")

    db.commit()
    loaded = next((s for s in get_show_card(db, show_id) if s.id == segment_id), updated)
    return _serialize_segments(db, show, [loaded], can_book=True)[0]


@router.delete("/shows/{show_id}/segments/{segment_id}", status_code=204)
def api_remove_segment(
    show_id: str,
    segment_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Remove a booked segment from an upcoming show."""
    show = _get_show_or_404(db, show_id)
    side = _booking_side(db, current_user.user_id, show)
    segment = db.query(ShowSegmentDB).filter_by(show_id=show_id, id=segment_id).first()
    if segment is not None and promoter_deal_service.joint_deal(db, show.id) is not None:
        booked_by = segment.booked_by_federation_id or show.federation_id
        if booked_by != side:
            raise HTTPException(status_code=403, detail="That segment is on the other promoter's half of the card.")
    elif side != show.federation_id:
        raise HTTPException(status_code=403, detail="You do not control this federation")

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
    side = _booking_side(db, current_user.user_id, show)
    joint = _make_room(db, show, side)

    try:
        # A wrestler with creative control in their contract won't be booked to lose.
        clause_service.check_planned_finish(db, data.participant_ids, data.planned_winner_id)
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
            title_federation_id=side,
            booked_by_federation_id=side,
        )
        if data.stakes:
            stakes_service.attach(db, db.get(MatchDB, seg.match_id), data.stakes)
        if data.interference:
            interference_service.attach(db, db.get(MatchDB, seg.match_id), side or show.federation_id,
                                        data.interference.helper_id, data.interference.helps_id)
        if data.unify_championship_id:
            unification_service.attach(db, db.get(MatchDB, seg.match_id), data.unify_championship_id)
        if data.kickoff:
            kickoff_service.mark(db, show, seg)
        if data.cinematic:
            cinematic_service.mark(db, show, seg, data.cinematic.story, data.cinematic.place)
        if data.referee_id:
            referee_service.assign(db, db.get(MatchDB, seg.match_id), side or show.federation_id, data.referee_id)
        if joint:
            seg.booked_by_federation_id = side
        db.commit()
        db.refresh(seg)
        return _serialize_segments(db, show, [seg])[0]
    except ValueError as e:
        _handle_value_error(e)


@router.get("/shows/{show_id}/cinematic")
def api_cinematic_options(
    show_id: str,
    wrestler_ids: str = Query(default="", max_length=400, description="Comma-separated, one side after the other"),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """The stories and places for a filmed match, and how well each story suits these people."""
    show = _get_show_or_404(db, show_id)
    _require_show_owner(db, current_user.user_id, show)
    return cinematic_service.options(db, show, [w for w in wrestler_ids.split(",") if w][:4])


@router.post("/shows/{show_id}/copy-last-card")
def api_copy_last_card(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Book the promotion's last played card again on this show, skipping what can't be rebooked."""
    from game_service import card_copy_service

    show = _get_show_or_404(db, show_id)
    side = _booking_side(db, current_user.user_id, show)
    if side != show.federation_id or promoter_deal_service.joint_deal(db, show.id) is not None:
        raise HTTPException(status_code=409, detail="Copying a card works on your own shows, not joint ones.")
    try:
        report = card_copy_service.copy_last(db, show)
    except card_copy_service.CopyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    db.commit()
    return report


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
    side = _booking_side(db, current_user.user_id, show)
    joint = _make_room(db, show, side)
    try:
        seg = svc_book_promo_segment(
            db, show_id, world_id=show.world_id,
            wrestler_id=wrestler_id,
            target_wrestler_id=target_wrestler_id,
            promo_type=promo_type, slot_id=slot_id,
            turn_wrestler_id=turn_wrestler_id, turn_alignment=turn_alignment,
            booked_by_federation_id=side if joint else None,
        )
        db.commit()
        db.refresh(seg)
        return _serialize_segments(db, show, [seg])[0]
    except ValueError as e:
        _handle_value_error(e)


@router.post("/shows/{show_id}/angles", response_model=ShowSegmentResponse, status_code=201)
def api_book_angle(
    show_id: str,
    data: AngleBookingRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Book a backstage confrontation, an interview or an attack on a show."""
    show = _get_show_or_404(db, show_id)
    side = _booking_side(db, current_user.user_id, show)
    joint = _make_room(db, show, side)
    try:
        if data.surprise:
            if data.partners or data.against:
                raise ValueError("A surprise works with one arrival: book the group without it")
            from game_service import surprise_service
            seg = surprise_service.book(
                db, show, data.kind, data.wrestler_id, data.target_wrestler_id,
                booked_by_federation_id=side if joint else None,
            )
        else:
            seg = svc_book_angle_segment(
                db, show_id, data.kind, data.wrestler_id, data.target_wrestler_id,
                description=data.description, booked_by_federation_id=side if joint else None,
                ends=data.ends, partners=data.partners, against=data.against,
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
    """Get match result details. Before the match runs, only its bookers see the planned finish."""
    match = _get_match_or_404(db, match_id)
    require_world_read_access(db, current_user, match.world_id, allow_spectator=True)
    result = MatchResultResponse.model_validate(match)
    if not match.is_completed:
        show = db.query(ShowDB).join(ShowSegmentDB, ShowSegmentDB.show_id == ShowDB.id).filter(
            ShowSegmentDB.match_id == match.id).first()
        if show is None or not _can_book(db, current_user.user_id, show):
            _hide_finish(result)
    return result


def _hide_finish(result: MatchResultResponse) -> None:
    result.winner_id = result.finish_type = result.finish_description = None


@router.get("/shows/{show_id}/results", response_model=List[ShowMatchResult])
def api_get_show_results(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Every match on a show at once, as ``GET /matches/{match_id}`` gives them, each with your own stars."""
    show = _get_show_or_404(db, show_id)
    matches = list({s.match.id: s.match for s in get_show_card(db, show_id) if s.match is not None}.values())
    results = [ShowMatchResult.model_validate(match) for match in matches]
    if can_read_world(db, current_user, show.world_id):
        stars = star_rating_service.of_many(db, show.world_id, matches, current_user.user_id)
        for result in results:
            result.my_stars = stars[result.id]
    if any(not result.is_completed for result in results) and not _can_book(db, current_user.user_id, show):
        for result in results:
            if not result.is_completed:
                _hide_finish(result)
    return results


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
    require_world_read_access(db, current_user, match.world_id, allow_spectator=True)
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

    # A match over a year old may keep only its highlights, each with its old place in the log.
    log = [{**entry, "index": entry.get("index", i)} for i, entry in enumerate(match.simulation_log or [])]
    if highlights_only:
        log = [entry for entry in log if entry.get("highlight_tier", 1) >= 2]

    match_story = show_storytelling.match_storytelling(match, completed=bool(match.is_completed))
    return {
        "match_id": match.id,
        "winner_id": match.winner_id,
        "finish_type": match.finish_type,
        "finish_description": match.finish_description,
        "match_rating": match.match_rating,
        "crowd_heat": match.crowd_heat,
        "duration_minutes": match.duration_minutes,
        "spots": log,
        "commentary": guest_call_service.without_accounts(commentary),
        "story": match_story.get("story"),
        "order": match_story.get("order"),
        "highlights_kept": bool((match.notes or {}).get("highlights_only")),
    }


# ---------------------------------------------------------------------------
# Take the booth
# ---------------------------------------------------------------------------

class GuestLine(BaseModel):
    spot_index: int = Field(ge=0)
    line: str = Field(max_length=guest_call_service.LINE_CHARS)


class GuestCall(BaseModel):
    lines: List[GuestLine] = Field(max_length=guest_call_service.MOMENTS)


@router.get("/matches/{match_id}/booth")
def api_booth_moments(match_id: str, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)):
    """The moments of a match a guest announcer calls."""
    match = _get_match_or_404(db, match_id)
    require_world_write_access(db, current_user, match.world_id)
    try:
        return {"moments": guest_call_service.moments(db, match)}
    except guest_call_service.GuestCallError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


@router.post("/matches/{match_id}/booth")
def api_take_the_booth(match_id: str, body: GuestCall, current_user: TokenData = Depends(get_current_user),
                       db: Session = Depends(get_db_sync)):
    """Call a match yourself and have it scored. Results don't change."""
    match = _get_match_or_404(db, match_id)
    require_world_write_access(db, current_user, match.world_id)
    user = db.get(UserDB, current_user.user_id)
    try:
        with llm_policy.world_scope(db, db.get(WorldDB, match.world_id)):
            result = guest_call_service.call(db, match, current_user.user_id, user.username if user else "Guest",
                                             {row.spot_index: row.line for row in body.lines})
    except guest_call_service.GuestCallError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return result


# ---------------------------------------------------------------------------
# Re-voice an old show
# ---------------------------------------------------------------------------

def _revoice_world(db: Session, user: TokenData, show: ShowDB) -> WorldDB:
    """Whoever runs the promotion spends the budget; for an AI promotion, the host in a shared world."""
    fed = db.get(GameFederationDB, show.federation_id)
    played = fed is not None and fed.is_npc is False
    require_world_write_access(db, user, show.world_id, show.federation_id if played else None)
    if not played:
        require_host_if_shared(db, user, show.world_id, "spend AI budget on another promotion's show")
    return db.get(WorldDB, show.world_id)


@router.get("/shows/{show_id}/revoice")
def api_revoice_view(show_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)):
    """Which of a past show's matches the AI booth could call properly, and about what it costs."""
    show = _get_show_or_404(db, show_id)
    world = _revoice_world(db, current_user, show)
    with llm_policy.world_scope(db, world):
        return revoice_service.view(db, world, show)


@router.post("/shows/{show_id}/revoice/{match_id}")
def api_revoice(show_id: str, match_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)):
    """Have the AI booth call one match again. Results don't change."""
    show = _get_show_or_404(db, show_id)
    world = _revoice_world(db, current_user, show)
    try:
        with llm_policy.world_scope(db, world):
            result = revoice_service.revoice(db, world, show, match_id)
    except revoice_service.RevoiceError as e:
        db.commit()  # a call that came back unusable still cost money, and the ledger says so
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return result
