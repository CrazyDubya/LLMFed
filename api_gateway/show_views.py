"""Shared show serialization helpers with federation financial redaction."""

from typing import Any

from models.game_models import ShowDB
from models.game_schemas import ShowResponse

SHOW_MONEY = ("venue_cost", "gate_revenue", "ppv_buys")


def redact_show_money(payload: dict[str, Any], show_money: bool) -> dict[str, Any]:
    """Null out private financial fields on a serialized show dict when show_money is False."""
    if not show_money:
        for field in SHOW_MONEY:
            if field in payload:
                payload[field] = None
    return payload


def show_view(show: ShowDB, show_money: bool, *, booked_segments: int | None = None) -> ShowResponse:
    """Serialize a show as anyone may watch it; its money only for those who can read its federation."""
    view = ShowResponse.model_validate(show)
    if booked_segments is not None:
        view = view.model_copy(update={"booked_segments": booked_segments})
    if not show_money:
        for field in SHOW_MONEY:
            if field in ShowResponse.model_fields:
                setattr(view, field, None)
    return view


def world_show_view(
    show: ShowDB,
    show_money: bool,
    *,
    federation_name: str,
    booked_segments: int = 0,
) -> dict[str, Any]:
    """Serialize a show summary for the world shows listing, redacting money when unauthorized."""
    return redact_show_money(
        {
            "id": show.id,
            "name": show.name,
            "show_type": show.show_type,
            "venue": show.venue,
            "region": show.region,
            "venue_cost": show.venue_cost,
            "capacity": show.capacity,
            "attendance": show.attendance,
            "game_date": show.game_date,
            "is_completed": show.is_completed,
            "is_canceled": show.is_canceled,
            "overall_rating": show.overall_rating,
            "tv_rating": show.tv_rating,
            "gate_revenue": show.gate_revenue,
            "ppv_buys": show.ppv_buys,
            "federation_id": show.federation_id,
            "federation_name": federation_name,
            "booked_segments": booked_segments,
        },
        show_money,
    )
