"""Booking routes: show creation, card edits, match details and play-by-play."""

import logging
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Response

from agent_service.database import get_db
from api_gateway.dependencies import require_world_write_access
from api_gateway.security import get_current_user, TokenData
from models.game_schemas import (
    ShowBookingRequest, ShowResponse, ShowSegmentResponse, ShowCardResponse,
    MatchResultResponse, PromoWrestlerSummary, AngleBookingRequest,
    MatchBooking, CardReorderRequest, ShowPresetResponse, JointShowInfo, JointShowSide, VenueMarketResponse,
)
from models.game_models import (
    GameFederationDB, GameWrestlerDB, ShowDB, MatchDB, MatchParticipantDB, ShowPresetDB, ShowSegmentDB,
)
from game_service import brand_service, commentary_service, promoter_deal_service
from game_service import feud_story, stakes_service
from game_service.world_service import get_venue_markets, lock_world_for_tick, require_federation_owner
from game_service.show_service import (
    create_show as svc_create_show, book_match as svc_book_match,
    book_promo_segment as svc_book_promo_segment, book_angle_segment as svc_book_angle_segment, get_show_card, get_card_promo_people,
    remove_segment as svc_remove_segment, reorder_card as svc_reorder_card, save_show_preset,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-booking"])


def _handle_value_error(e: ValueError):
    raise HTTPException(status_code=400, detail=str(e))


async def _get_show_or_404(db: AsyncSession, show_id: str) -> ShowDB:
    """Fetch a show by ID or raise a 404."""
    show = await db.get(ShowDB, show_id)
    if not show:
        raise HTTPException(status_code=404, detail="Show not found")
    return show


async def _get_match_or_404(db: AsyncSession, match_id: str) -> MatchDB:
    """Fetch a match by ID or raise a 404."""
    match = (await db.scalars(
        select(MatchDB)
        .options(selectinload(MatchDB.participants).selectinload(MatchParticipantDB.wrestler))
        .where(MatchDB.id == match_id)
    )).first()
    if not match:
        raise HTTPException(status_code=404, detail="Match not found")
    return match


async def _require_show_owner(db: AsyncSession, user_id: str, show: ShowDB):
    """Verify the current user controls the federation that owns this show."""
    try:
        await require_federation_owner(db, user_id, show.federation_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=403, detail=str(e))


async def _booking_side(db: AsyncSession, user_id: str, show: ShowDB) -> str:
    """The promotion this user books for on this show: the host, or the guest of a joint supershow."""
    try:
        await require_federation_owner(db, user_id, show.federation_id)
        return show.federation_id
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        deal = await promoter_deal_service.joint_deal(db, show.id)
        guest_id = (deal.terms or {}).get("guest_federation_id") if deal else None
        if guest_id:
            try:
                await require_federation_owner(db, user_id, guest_id)
                return guest_id
            except (ValueError, PermissionError):
                pass
        raise HTTPException(status_code=403, detail=str(e))


async def _make_room(db: AsyncSession, show: ShowDB, side: str) -> bool:
    """Check this side's half of a joint card has room. True when the show is joint."""
    if await promoter_deal_service.joint_deal(db, show.id) is None:
        return False
    try:
        await promoter_deal_service.booking_room(db, show, side)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    return True


async def _joint_info(db: AsyncSession, show: ShowDB) -> Optional[JointShowInfo]:
    deal = await promoter_deal_service.joint_deal(db, show.id)
    if deal is None:
        return None
    terms = deal.terms or {}
    sides = {}
    for key in ("host_federation_id", "guest_federation_id"):
        fed = await db.get(GameFederationDB, terms.get(key))
        sides[key] = JointShowSide(federation_id=terms.get(key), name=fed.name if fed else "")
    return JointShowInfo(
        deal_id=deal.id, host=sides["host_federation_id"], guest=sides["guest_federation_id"],
        guest_share=terms.get("guest_share") or 50,
        segments_each=terms.get("segments_each") or promoter_deal_service.DEFAULT_SEGMENTS_EACH,
    )


# ---------------------------------------------------------------------------
# Show creation
# ---------------------------------------------------------------------------

async def _require_booking_federation(db: AsyncSession, user: TokenData, federation_id: str) -> GameFederationDB:
    fed = await db.get(GameFederationDB, federation_id)
    if fed is None:
        raise HTTPException(status_code=404, detail="Federation not found")
    await require_world_write_access(db, user, fed.world_id, federation_id)
    return fed


def _federation_presets_stmt(federation: GameFederationDB):
    return select(ShowPresetDB).where(
        ShowPresetDB.world_id == federation.world_id, ShowPresetDB.federation_id == federation.id,
    )


@router.get("/federations/{federation_id}/venues", response_model=list[VenueMarketResponse])
async def api_list_venue_markets(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return get_venue_markets(await _require_booking_federation(db, current_user, federation_id))


async def _get_preset_or_404(db: AsyncSession, federation: GameFederationDB, preset_id: str) -> ShowPresetDB:
    preset = (await db.scalars(_federation_presets_stmt(federation).where(ShowPresetDB.id == preset_id))).first()
    if preset is None:
        raise HTTPException(status_code=404, detail="Show preset not found")
    return preset


@router.get("/federations/{federation_id}/show-presets", response_model=list[ShowPresetResponse])
async def api_list_show_presets(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fed = await _require_booking_federation(db, current_user, federation_id)
    return list((await db.scalars(_federation_presets_stmt(fed).order_by(ShowPresetDB.name, ShowPresetDB.id))).all())


@router.post("/shows/{show_id}/preset", response_model=ShowPresetResponse, status_code=201)
async def api_save_show_preset(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    show = await _get_show_or_404(db, show_id)
    await require_world_write_access(db, current_user, show.world_id, show.federation_id)
    preset = await save_show_preset(db, show)
    await db.commit()
    return preset


@router.delete("/federations/{federation_id}/show-presets/{preset_id}", status_code=204)
async def api_delete_show_preset(
    federation_id: str,
    preset_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    fed = await _require_booking_federation(db, current_user, federation_id)
    await db.delete(await _get_preset_or_404(db, fed, preset_id))
    await db.commit()


@router.post("/federations/{federation_id}/shows", response_model=ShowResponse, status_code=201)
async def api_create_show(
    federation_id: str,
    data: ShowBookingRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Create a new show for a federation (promoter action)."""
    fed = await _require_booking_federation(db, current_user, federation_id)
    if data.show_type == "ppv":
        await lock_world_for_tick(db, fed.world_id)
    preset = await _get_preset_or_404(db, fed, data.preset_id) if data.preset_id is not None else None
    if data.brand_id is not None and not any(b.id == data.brand_id for b in await brand_service.brands(db, fed.id)):
        raise HTTPException(status_code=404, detail="Brand not found")
    venue = data.venue or (None if preset is not None and preset.venue is None else "Arena")
    region = preset.region if preset is not None and "region" not in data.model_fields_set else data.region

    try:
        show = await svc_create_show(
            db, fed.world_id, federation_id,
            data.name, data.show_type, venue,
            data.capacity, data.game_date, preset=preset, region=region, brand_id=data.brand_id,
        )
    except ValueError as e:
        _handle_value_error(e)
    await db.commit()
    await db.refresh(show)
    return ShowResponse.model_validate(show)


# ---------------------------------------------------------------------------
# Show card
# ---------------------------------------------------------------------------

async def _serialize_segments(
    db: AsyncSession, show: ShowDB, segments: list[ShowSegmentDB], *, can_book: bool = True,
) -> list[ShowSegmentResponse]:
    seg_ids = [s.id for s in segments]
    if seg_ids:
        await db.scalars(
            select(ShowSegmentDB)
            .where(ShowSegmentDB.id.in_(seg_ids))
            .options(
                selectinload(ShowSegmentDB.match)
                .selectinload(MatchDB.participants)
                .selectinload(MatchParticipantDB.wrestler)
            )
        )
    promo_people = await get_card_promo_people(db, show.world_id, segments)
    responses = []
    for segment in segments:
        response = ShowSegmentResponse.model_validate(segment)
        people = promo_people.get(segment.promo_id) if segment.segment_type == "promo" else None
        if people:
            speaker, target = people
            response.promo_speaker = PromoWrestlerSummary.model_validate(speaker)
            if target:
                response.promo_target = PromoWrestlerSummary.model_validate(target)
        if segment.angle:
            await _fill_angle_cast(db, segment, response, can_book=can_book)
        responses.append(response)
    return responses


async def _fill_angle_cast(db: AsyncSession, segment: ShowSegmentDB, response: ShowSegmentResponse,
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
    for key, field in (("wrestler_id", "promo_speaker"), ("target_wrestler_id", "promo_target")):
        wrestler = await db.get(GameWrestlerDB, angle[key]) if angle.get(key) else None
        if wrestler is not None:
            setattr(response, field, PromoWrestlerSummary.model_validate(wrestler))


@router.get("/shows/{show_id}/card", response_model=ShowCardResponse)
async def api_get_show_card(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get the full card for a show."""
    show = await _get_show_or_404(db, show_id)

    segments = await get_show_card(db, show_id)
    impact = show.audience_impact or {}
    house_report = impact if show.show_type == "house_show" and impact.get("house_show") else None
    return ShowCardResponse(
        show=ShowResponse.model_validate(show),
        segments=await _serialize_segments(db, show, segments, can_book=await _can_book(db, current_user.user_id, show)),
        joint=await _joint_info(db, show),
        house_report=house_report,
        hype=await feud_story.packages_for(db, show) if show.show_type == "ppv" else [],
        **await _brand_fields(db, show),
    )


async def _can_book(db: AsyncSession, user_id: str, show: ShowDB) -> bool:
    try:
        await _booking_side(db, user_id, show)
        return True
    except HTTPException:
        return False


async def _brand_fields(db: AsyncSession, show: ShowDB) -> dict:
    if not show.brand_id:
        return {}
    brand = next((b for b in await brand_service.brands(db, show.federation_id) if b.id == show.brand_id), None)
    if brand is None:
        return {}
    return {"brand_name": brand.name, "brand_wrestler_ids": sorted(await brand_service.show_roster_ids(db, show) or ())}


@router.patch("/shows/{show_id}/card/order", response_model=ShowCardResponse)
async def api_reorder_card(
    show_id: str,
    data: CardReorderRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Reorder the segments on a show's card."""
    show = await _get_show_or_404(db, show_id)
    await _require_show_owner(db, current_user.user_id, show)

    try:
        await svc_reorder_card(db, show_id, data.segment_order)
    except ValueError as e:
        _handle_value_error(e)
    await db.commit()

    segments = await get_show_card(db, show_id)
    return ShowCardResponse(
        show=ShowResponse.model_validate(show),
        segments=await _serialize_segments(db, show, segments),
        joint=await _joint_info(db, show),
    )


@router.delete("/shows/{show_id}/segments/{segment_id}", status_code=204)
async def api_remove_segment(
    show_id: str,
    segment_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Remove a booked segment from an upcoming show."""
    show = await _get_show_or_404(db, show_id)
    side = await _booking_side(db, current_user.user_id, show)
    segment = (await db.scalars(select(ShowSegmentDB).filter_by(show_id=show_id, id=segment_id))).first()
    if segment is not None and await promoter_deal_service.joint_deal(db, show.id) is not None:
        booked_by = segment.booked_by_federation_id or show.federation_id
        if booked_by != side:
            raise HTTPException(status_code=403, detail="That segment is on the other promoter's half of the card.")
    elif side != show.federation_id:
        raise HTTPException(status_code=403, detail="You do not control this federation")

    try:
        removed = await svc_remove_segment(db, show_id, segment_id)
    except ValueError as e:
        _handle_value_error(e)
    if not removed:
        raise HTTPException(status_code=404, detail="Segment not found on this show")

    await db.commit()
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Match booking
# ---------------------------------------------------------------------------

@router.post("/shows/{show_id}/matches", response_model=ShowSegmentResponse, status_code=201)
async def api_book_match(
    show_id: str,
    data: MatchBooking,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Book a match on a show."""
    show = await _get_show_or_404(db, show_id)
    side = await _booking_side(db, current_user.user_id, show)
    joint = await _make_room(db, show, side)

    try:
        seg = await svc_book_match(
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
        )
        if data.stakes:
            await stakes_service.attach(db, await db.get(MatchDB, seg.match_id), data.stakes)
        if joint:
            seg.booked_by_federation_id = side
        await db.commit()
        seg = (await db.scalars(
            select(ShowSegmentDB)
            .where(ShowSegmentDB.id == seg.id)
            .options(
                selectinload(ShowSegmentDB.match)
                .selectinload(MatchDB.participants)
                .selectinload(MatchParticipantDB.wrestler)
            )
        )).one()
        return ShowSegmentResponse.model_validate(seg)
    except ValueError as e:
        _handle_value_error(e)


# ---------------------------------------------------------------------------
# Promo booking
# ---------------------------------------------------------------------------

@router.post("/shows/{show_id}/promos", response_model=ShowSegmentResponse, status_code=201)
async def api_book_promo(
    show_id: str,
    wrestler_id: str,
    target_wrestler_id: Optional[str] = None,
    promo_type: str = "in_ring",
    slot_id: Optional[str] = None,
    turn_wrestler_id: Optional[str] = None,
    turn_alignment: Optional[str] = None,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Book a promo segment on a show."""
    show = await _get_show_or_404(db, show_id)
    side = await _booking_side(db, current_user.user_id, show)
    joint = await _make_room(db, show, side)
    try:
        seg = await svc_book_promo_segment(
            db, show_id, world_id=show.world_id,
            wrestler_id=wrestler_id,
            target_wrestler_id=target_wrestler_id,
            promo_type=promo_type, slot_id=slot_id,
            turn_wrestler_id=turn_wrestler_id, turn_alignment=turn_alignment,
            booked_by_federation_id=side if joint else None,
        )
        await db.commit()
        await db.refresh(seg)
        return (await _serialize_segments(db, show, [seg]))[0]
    except ValueError as e:
        _handle_value_error(e)


@router.post("/shows/{show_id}/angles", response_model=ShowSegmentResponse, status_code=201)
async def api_book_angle(
    show_id: str,
    data: AngleBookingRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Book a backstage confrontation, an interview or an attack on a show."""
    show = await _get_show_or_404(db, show_id)
    side = await _booking_side(db, current_user.user_id, show)
    joint = await _make_room(db, show, side)
    try:
        if data.surprise:
            from game_service import surprise_service
            seg = await surprise_service.book(
                db, show, data.kind, data.wrestler_id, data.target_wrestler_id,
                booked_by_federation_id=side if joint else None,
            )
        else:
            seg = await svc_book_angle_segment(
                db, show_id, data.kind, data.wrestler_id, data.target_wrestler_id,
                description=data.description, booked_by_federation_id=side if joint else None,
            )
        await db.commit()
        await db.refresh(seg)
        return (await _serialize_segments(db, show, [seg]))[0]
    except ValueError as e:
        _handle_value_error(e)


# ---------------------------------------------------------------------------
# Match details
# ---------------------------------------------------------------------------

@router.get("/matches/{match_id}", response_model=MatchResultResponse)
async def api_get_match(
    match_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get match result details."""
    match = await _get_match_or_404(db, match_id)
    return MatchResultResponse.model_validate(match)


# ---------------------------------------------------------------------------
# Match play-by-play
# ---------------------------------------------------------------------------

@router.get("/matches/{match_id}/play-by-play")
async def api_get_play_by_play(
    match_id: str,
    highlights_only: bool = False,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get match play-by-play from simulation log, with the booth's commentary.

    Each spot carries ``index``, its position in the full log, which is what a
    commentary line's ``spot_index`` points at. A match the booth hasn't called
    yet is called now from templates (the LLM is only used while the show runs,
    so viewing a match never spends a world's budget).
    """
    match = await _get_match_or_404(db, match_id)
    if not match.is_completed:
        raise HTTPException(status_code=400, detail="Match not yet completed")

    commentary = match.commentary
    if not commentary:
        try:
            commentary = await commentary_service.ensure_commentary(db, match, allow_llm=False, commit=True)
        except Exception as e:
            await db.rollback()
            logger.warning("Commentary failed for match %s: %s", match_id, e)
            commentary = None
            match = await _get_match_or_404(db, match_id)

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
        "story": (match.notes or {}).get("story"),
        "order": (match.notes or {}).get("order"),
    }
