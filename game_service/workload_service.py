"""Workload view: how hard each wrestler on a roster has been worked lately.

For every signed wrestler: matches and minutes in the last 30 days (shows
dated after today minus 30 days, up to and including today), matches in the
last 7 days, current condition and the injury-risk multiplier that condition
carries when they are booked (``injuries.condition_risk``).

Warnings: ``overworked`` at ``CONDITIONING_OVERWORK_THRESHOLD`` or more
matches in seven days (conditioning drops), and ``worn`` below the safe
condition (each booking carries a raised injury risk). The list is sorted
with the most at risk first.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List

from sqlalchemy.orm import Session

from game_service import injuries
from game_service import lifecycle_constants as LC
from game_service.world_service import get_roster
from models.game_models import MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB

WINDOW_DAYS = 30
WEEK_DAYS = 7


def _since(today: str, days: int) -> str:
    return (date.fromisoformat(today[:10]) - timedelta(days=days)).isoformat()


def workload(db: Session, federation_id: str, today: str) -> Dict:
    roster = get_roster(db, federation_id)
    ids = [w.id for w in roster]
    start, week_start = _since(today, WINDOW_DAYS), _since(today, WEEK_DAYS)
    rows = (db.query(MatchParticipantDB.wrestler_id, MatchDB.id, MatchDB.duration_minutes, ShowDB.game_date)
            .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchParticipantDB.wrestler_id.in_(ids), MatchParticipantDB.role == "competitor",
                    MatchDB.is_completed.is_(True), ShowDB.game_date > start, ShowDB.game_date <= today)
            .all()) if ids else []
    tally: Dict[str, Dict] = {wid: {"matches": 0, "minutes": 0, "week": 0, "seen": set()} for wid in ids}
    for wid, mid, minutes, day in rows:
        t = tally[wid]
        if mid in t["seen"]:
            continue
        t["seen"].add(mid)
        t["matches"] += 1
        t["minutes"] += minutes or 0
        if day > week_start:
            t["week"] += 1
    out: List[Dict] = []
    for w in roster:
        t = tally[w.id]
        risk = round(injuries.condition_risk(w.condition), 2)
        warnings = []
        if t["week"] >= LC.CONDITIONING_OVERWORK_THRESHOLD:
            warnings.append("overworked")
        if (w.condition if w.condition is not None else 100) < injuries.SAFE_CONDITION:
            warnings.append("worn")
        out.append({"wrestler_id": w.id, "name": w.name, "matches": t["matches"], "minutes": t["minutes"],
                    "matches_this_week": t["week"], "condition": w.condition, "injury_risk": risk,
                    "injured": bool(w.is_injured), "warnings": warnings})
    out.sort(key=lambda r: (-r["injury_risk"], -len(r["warnings"]), -r["minutes"], r["name"]))
    return {"federation_id": federation_id, "as_of": today, "window_days": WINDOW_DAYS,
            "overwork_per_week": LC.CONDITIONING_OVERWORK_THRESHOLD, "wrestlers": out}
