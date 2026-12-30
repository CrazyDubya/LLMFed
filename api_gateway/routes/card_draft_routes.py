"""Draft my card: propose a whole card for a promoter's show, then book it on their word."""

from typing import List, Literal, Optional, Tuple

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.routes.booking_routes import (
    _get_show_or_404, _joint_info, _require_show_owner, _serialize_segments,
)
from api_gateway.security import TokenData, get_current_user
from game_service import card_draft_service, draft_orders, promoter_deal_service
from game_service.show_service import get_show_card
from models.game_schemas import ShowCardResponse, ShowResponse

router = APIRouter(prefix="/game", tags=["game-card-draft"])


class DraftSegment(BaseModel):
    kind: Literal["match", "promo", "angle"]
    participant_ids: List[str] = Field(default_factory=list, max_length=10)
    match_type: Optional[str] = Field(default=None, max_length=30)
    stipulation: Optional[str] = Field(default=None, max_length=100)
    is_title_match: bool = False
    championship_id: Optional[str] = None
    planned_winner_id: Optional[str] = None
    planned_finish: Optional[str] = Field(default=None, max_length=30)
    request_id: Optional[str] = None
    wrestler_id: Optional[str] = None
    angle_kind: Optional[Literal["backstage", "interview", "attack"]] = None
    target_wrestler_id: Optional[str] = None
    surprise: bool = False


class DraftOrders(BaseModel):
    """What the promoter wants from the draft. Everything is optional."""

    must_use: List[str] = Field(default_factory=list, max_length=12)
    keep_off: List[str] = Field(default_factory=list, max_length=40)
    keep_apart: List[Tuple[str, str]] = Field(default_factory=list, max_length=10)
    winners: List[str] = Field(default_factory=list, max_length=8)
    matches: Optional[int] = Field(default=None, ge=1, le=draft_orders.MAX_MATCHES)


class BookDraftRequest(BaseModel):
    segments: List[DraftSegment] = Field(max_length=card_draft_service.MAX_DRAFT_SEGMENTS)


@router.post("/shows/{show_id}/card-draft")
def api_draft_card(
    show_id: str,
    data: Optional[DraftOrders] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Propose a whole card for an empty show, following any orders. Nothing is booked."""
    show = _get_show_or_404(db, show_id)
    _require_show_owner(db, current_user.user_id, show)
    try:
        orders = draft_orders.Orders(**data.model_dump()) if data else None
        result = card_draft_service.draft(db, show, orders)
    except card_draft_service.DraftError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    joint = promoter_deal_service.joint_deal(db, show.id)
    if joint is not None:
        # On a joint supershow the host drafts only its own half; keep the main event last.
        each = (joint.terms or {}).get("segments_each") or promoter_deal_service.DEFAULT_SEGMENTS_EACH
        segments = result["segments"]
        if len(segments) > each:
            result["segments"] = segments[:each - 1] + segments[-1:]
    return result


@router.post("/shows/{show_id}/card-draft/book", response_model=ShowCardResponse)
def api_book_draft(
    show_id: str,
    data: BookDraftRequest,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Book a drafted card the promoter confirmed, all or nothing."""
    show = _get_show_or_404(db, show_id)
    _require_show_owner(db, current_user.user_id, show)
    for item in data.segments:
        if item.kind == "promo" and not item.wrestler_id:
            raise HTTPException(status_code=422, detail="A promo needs a wrestler")
        if item.kind == "match" and len(item.participant_ids) < 2:
            raise HTTPException(status_code=422, detail="A match needs at least two wrestlers")
        if item.kind == "angle":
            if not item.wrestler_id:
                raise HTTPException(status_code=422, detail="An angle needs a wrestler")
            if not item.angle_kind:
                raise HTTPException(status_code=422, detail="An angle needs an angle_kind")
            if item.angle_kind in ("backstage", "attack") and not item.target_wrestler_id:
                raise HTTPException(status_code=422, detail="A backstage confrontation or attack needs a target wrestler")
    joint = promoter_deal_service.joint_deal(db, show.id)
    if joint is not None:
        each = (joint.terms or {}).get("segments_each") or promoter_deal_service.DEFAULT_SEGMENTS_EACH
        if promoter_deal_service.segments_booked(db, show, show.federation_id) + len(data.segments) > each:
            raise HTTPException(status_code=409, detail=f"Your half of this joint card is {each} segments.")
    try:
        card_draft_service.book(db, show, [s.model_dump() for s in data.segments])
        db.commit()
    except card_draft_service.DraftError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    db.refresh(show)
    return ShowCardResponse(
        show=ShowResponse.model_validate(show),
        segments=_serialize_segments(db, show, get_show_card(db, show_id)),
        joint=_joint_info(db, show),
    )
