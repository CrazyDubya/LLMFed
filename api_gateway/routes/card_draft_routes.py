from sqlalchemy.ext.asyncio import AsyncSession
"""Draft my card: propose a whole card for a promoter's show, then book it on their word."""

from typing import List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from agent_service.database import get_db
from api_gateway.routes.booking_routes import (
    _get_show_or_404, _joint_info, _require_show_owner, _serialize_segments,
)
from api_gateway.security import TokenData, get_current_user
from game_service import card_draft_service, promoter_deal_service
from game_service.show_service import get_show_card
from models.game_schemas import ShowCardResponse, ShowResponse

router = APIRouter(prefix="/game", tags=["game-card-draft"])


class DraftSegment(BaseModel):
    kind: Literal["match", "promo"]
    participant_ids: List[str] = Field(default_factory=list, max_length=8)
    match_type: Optional[str] = Field(default=None, max_length=30)
    stipulation: Optional[str] = Field(default=None, max_length=100)
    is_title_match: bool = False
    championship_id: Optional[str] = None
    planned_winner_id: Optional[str] = None
    planned_finish: Optional[str] = Field(default=None, max_length=30)
    request_id: Optional[str] = None
    wrestler_id: Optional[str] = None


class BookDraftRequest(BaseModel):
    segments: List[DraftSegment] = Field(max_length=card_draft_service.MAX_DRAFT_SEGMENTS)


@router.post("/shows/{show_id}/card-draft")
async def api_draft_card(
    show_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Propose a whole card for an empty show. Nothing is booked."""
    show = await _get_show_or_404(db, show_id)
    await _require_show_owner(db, current_user.user_id, show)
    try:
        result = await card_draft_service.draft(db, show)
    except card_draft_service.DraftError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    joint = await promoter_deal_service.joint_deal(db, show.id)
    if joint is not None:
        # On a joint supershow the host drafts only its own half; keep the main event last.
        each = (joint.terms or {}).get("segments_each") or promoter_deal_service.DEFAULT_SEGMENTS_EACH
        segments = result["segments"]
        if len(segments) > each:
            result["segments"] = segments[:each - 1] + segments[-1:]
    return result


@router.post("/shows/{show_id}/card-draft/book", response_model=ShowCardResponse)
async def api_book_draft(
    show_id: str,
    data: BookDraftRequest,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Book a drafted card the promoter confirmed, all or nothing."""
    show = await _get_show_or_404(db, show_id)
    await _require_show_owner(db, current_user.user_id, show)
    for item in data.segments:
        if item.kind == "promo" and not item.wrestler_id:
            raise HTTPException(status_code=422, detail="A promo needs a wrestler")
        if item.kind == "match" and len(item.participant_ids) < 2:
            raise HTTPException(status_code=422, detail="A match needs at least two wrestlers")
    joint = await promoter_deal_service.joint_deal(db, show.id)
    if joint is not None:
        each = (joint.terms or {}).get("segments_each") or promoter_deal_service.DEFAULT_SEGMENTS_EACH
        if await promoter_deal_service.segments_booked(db, show, show.federation_id) + len(data.segments) > each:
            raise HTTPException(status_code=409, detail=f"Your half of this joint card is {each} segments.")
    try:
        await card_draft_service.book(db, show, [s.model_dump() for s in data.segments])
        await db.commit()
    except card_draft_service.DraftError as e:
        await db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    await db.refresh(show)
    return ShowCardResponse(
        show=ShowResponse.model_validate(show),
        segments=await _serialize_segments(db, show, await get_show_card(db, show_id)),
        joint=await _joint_info(db, show),
    )
