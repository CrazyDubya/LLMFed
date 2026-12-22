"""Ratings history: a promotion's TV shows over time, with a trend line.

Lists the promotion's played shows that drew a TV rating (weekly TV and
PPVs), oldest first, up to the last 26: the show's star rating, its TV
rating and, where quarter-hour figures exist, the average viewers across its
segments. The trend is a least-squares line through the TV ratings, given as
the change per show and a word for its direction: rising, falling (more than
0.02 a show either way) or flat. Fewer than three rated shows give no trend.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from sqlalchemy.orm import Session

from models.game_models import GameFederationDB, ShowDB

LIMIT = 26
FLAT = 0.02


def _viewers(show: ShowDB) -> Optional[int]:
    rows = show.quarter_hours if isinstance(show.quarter_hours, list) else []
    values = [r.get("viewers") for r in rows if isinstance(r, dict) and isinstance(r.get("viewers"), (int, float))]
    return round(sum(values) / len(values)) if values else None


def slope(values: List[float]) -> Optional[float]:
    n = len(values)
    if n < 3:
        return None
    mean_x = (n - 1) / 2
    mean_y = sum(values) / n
    den = sum((i - mean_x) ** 2 for i in range(n))
    return sum((i - mean_x) * (v - mean_y) for i, v in enumerate(values)) / den


def history(db: Session, fed: GameFederationDB, limit: int = LIMIT) -> Dict:
    shows = (db.query(ShowDB)
             .filter(ShowDB.federation_id == fed.id, ShowDB.is_completed.is_(True), ShowDB.tv_rating.isnot(None))
             .order_by(ShowDB.game_date.desc(), ShowDB.created_at.desc()).limit(max(1, min(limit, 104))).all())
    shows.reverse()
    points = [{"show_id": s.id, "date": s.game_date, "name": s.name, "type": s.show_type,
               "rating": s.overall_rating, "tv_rating": s.tv_rating, "viewers": _viewers(s)} for s in shows]
    m = slope([p["tv_rating"] for p in points])
    trend = None
    if m is not None:
        trend = {"per_show": round(m, 3),
                 "direction": "rising" if m > FLAT else "falling" if m < -FLAT else "flat"}
    return {"federation_id": fed.id, "points": points, "trend": trend}
