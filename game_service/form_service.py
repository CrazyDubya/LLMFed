"""Form guide: each wrestler's last five results and the average stars of those matches.

Booking needs recent form at a glance. For every wrestler on a promotion's
roster this reads their last five played matches (any promotion, as a
competitor only, newest first) and gives a letter for each: W won, L lost
(someone else won), D draw or no winner. ``average`` is the mean match rating
of the rated ones among those five, to two places, or None.
"""

from __future__ import annotations

from typing import Dict, Iterable, List

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service.world_service import get_roster
from models.game_models import MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB

LAST = 5


def form_for(db: Session, wrestler_ids: Iterable[str]) -> Dict[str, Dict]:
    ids = list(dict.fromkeys(wrestler_ids))
    out: Dict[str, Dict] = {wid: {"results": [], "average": None} for wid in ids}
    if not ids:
        return out
    latest_first = (ShowDB.game_date.desc(), ShowSegmentDB.position.desc(), MatchDB.id)
    ranked = (db.query(MatchParticipantDB.wrestler_id, MatchParticipantDB.is_winner, MatchDB.id, MatchDB.match_rating,
                       func.row_number().over(partition_by=MatchParticipantDB.wrestler_id,
                                              order_by=latest_first).label("back"))
            .join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchParticipantDB.wrestler_id.in_(ids), MatchParticipantDB.role == "competitor",
                    MatchDB.is_completed.is_(True), ShowDB.is_completed.is_(True))
            .subquery())
    picked: Dict[str, List] = {wid: [] for wid in ids}
    for wid, won, mid, rating, _ in db.query(ranked).filter(ranked.c.back <= LAST).order_by(ranked.c.back):
        picked[wid].append((mid, bool(won), rating))
    match_ids = {mid for lst in picked.values() for mid, _w, _r in lst}
    decided = {mid for (mid,) in db.query(MatchParticipantDB.match_id).filter(
        MatchParticipantDB.match_id.in_(match_ids), MatchParticipantDB.is_winner.is_(True))} if match_ids else set()
    for wid, lst in picked.items():
        out[wid]["results"] = ["W" if won else ("L" if mid in decided else "D") for mid, won, _r in lst]
        rated = [r for _m, _w, r in lst if r is not None]
        out[wid]["average"] = round(sum(rated) / len(rated), 2) if rated else None
    return out


def federation_form(db: Session, federation_id: str) -> Dict:
    roster = get_roster(db, federation_id)
    return {"federation_id": federation_id, "last": LAST, "form": form_for(db, [w.id for w in roster])}
