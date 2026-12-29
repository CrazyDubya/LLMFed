"""Crowd memory per city: a market remembers the last show a promotion brought it.

A great night makes the next ticket easier to sell in that market; a dud makes
it harder. The pull fades as the night recedes and is gone after
``DECAY_DAYS``. Markets are the show's region (PPVs play the home region, as
attendance already treats them). Nothing is stored: the memory is read from
the promotion's finished shows, so it is the same every time it is asked.

    fill change = (rating - 3.0) * 0.04 * (1 - days since / 90), within ±0.08
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from models.game_models import GameFederationDB, ShowDB

NEUTRAL_RATING = 3.0
FILL_PER_STAR = 0.04
MAX_CHANGE = 0.08
DECAY_DAYS = 90
LOOKBACK_SHOWS = 60


def market_of(show: Any, fed: Optional[GameFederationDB]) -> Optional[str]:
    """The market a show plays to, as attendance reads it."""
    if getattr(show, "show_type", None) != "ppv" and getattr(show, "region", None):
        return show.region
    return fed.home_region if fed is not None else None


def _days(a: str, b: str) -> int:
    try:
        return (date.fromisoformat(b) - date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return DECAY_DAYS


def memory(db: Session, fed: Optional[GameFederationDB], region: Optional[str], on_date: Optional[str]) -> Optional[Dict]:
    """What this market remembers of the promotion's last show there, or None."""
    if fed is None or not region or not on_date:
        return None
    shows = (db.query(ShowDB.name, ShowDB.overall_rating, ShowDB.game_date, ShowDB.show_type, ShowDB.region)
             .filter(ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(True),
                     ShowDB.is_canceled.is_(False), ShowDB.overall_rating.isnot(None),
                     ShowDB.game_date < on_date)
             .order_by(ShowDB.game_date.desc(), ShowDB.name.desc())
             .limit(LOOKBACK_SHOWS).all())
    last = next((s for s in shows if market_of(s, fed) == region), None)
    if last is None:
        return None
    days = max(0, _days(last.game_date, on_date))
    fade = max(0.0, 1.0 - days / DECAY_DAYS)
    raw = (float(last.overall_rating) - NEUTRAL_RATING) * FILL_PER_STAR
    change = round(max(-MAX_CHANGE, min(MAX_CHANGE, raw)) * fade, 4)
    return {"show": last.name, "rating": round(float(last.overall_rating), 1), "date": last.game_date,
            "days_ago": days, "fill_change": change}


def fill_change(db: Session, show: ShowDB, fed: Optional[GameFederationDB]) -> float:
    """How much the market's memory moves this show's fill rate."""
    if db is None:
        return 0.0
    mem = memory(db, fed, market_of(show, fed), getattr(show, "game_date", None))
    return mem["fill_change"] if mem else 0.0
