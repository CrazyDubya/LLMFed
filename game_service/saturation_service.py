"""Market saturation: too many shows in one region in a month thins the crowds.

Fans in a region only have so much money and so many free nights. Count the
shows booked in a region (by any promotion, played or still to come, not
cancelled) in the 30 days before a show. The first four are free; each one
past that takes 3% off the show's fill rate, up to 15%.

A show's region is where attendance places it: its own region, or for a
pay-per-view the promotion's home region (game_service.crowd_memory_service).
Nothing is stored or random: it's read from the shows each time.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, Optional

from sqlalchemy.orm import Session

from models.game_models import GameFederationDB, ShowDB

WINDOW_DAYS = 30
FREE_SHOWS = 4
FILL_PER_SHOW = 0.03
MAX_PENALTY = 0.15


def _window(on_date: str):
    end = date.fromisoformat(on_date[:10])
    return (end - timedelta(days=WINDOW_DAYS)).isoformat(), end.isoformat()


def crowded(db: Session, world_id: Optional[str], region: Optional[str], on_date: Optional[str],
            exclude_show_id: Optional[str] = None) -> Optional[Dict]:
    """How busy a region is in the 30 days before a date, and what it costs a show there."""
    if db is None or not world_id or not region or not on_date:
        return None
    try:
        start, end = _window(on_date)
    except ValueError:
        return None
    rows = (db.query(ShowDB.id, ShowDB.region, ShowDB.show_type, GameFederationDB.home_region)
            .join(GameFederationDB, GameFederationDB.id == ShowDB.federation_id)
            .filter(ShowDB.world_id == world_id, ShowDB.is_canceled.is_(False),
                    ShowDB.game_date >= start, ShowDB.game_date < end).all())
    count = 0
    for sid, show_region, show_type, home in rows:
        if sid == exclude_show_id:
            continue
        where = show_region if show_type != "ppv" and show_region else home
        if where == region:
            count += 1
    extra = max(0, count - FREE_SHOWS)
    return {"region": region, "shows": count, "free": FREE_SHOWS,
            "fill_change": -round(min(MAX_PENALTY, extra * FILL_PER_SHOW), 4)}


def fill_change(db: Session, show: ShowDB, fed: Optional[GameFederationDB]) -> float:
    from game_service import crowd_memory_service, festival_service
    if festival_service.in_town(db, show):
        return 0.0  # fans travel in for festival week
    busy = crowded(db, getattr(show, "world_id", None), crowd_memory_service.market_of(show, fed),
                   getattr(show, "game_date", None), getattr(show, "id", None))
    return busy["fill_change"] if busy else 0.0
