"""The record of what a franchise decided: what it weighed, why it picked what it did, and what came of it.

Private to the promotion's owner, like its guidance. Eight weeks after a
decision that matters, :func:`settle_outcomes` looks at how things stand and
writes what it led to beside it.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from models.franchise_models import FranchiseDecisionDB
from models.game_models import (
    GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
)

OUTCOME_DAYS = 56
# Routine decisions older than this are dropped; the ones that mattered stay.
KEEP_ROUTINE_DAYS = 400
# What a decision is judged by: everything by the shows, these by the money too.
MONEY_KINDS = ("season_plan", "business", "school", "deal", "buyout", "culture")
MATTERS = 2  # weight from which a decision gets an outcome and is kept


def after(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _recent_rating(db: Session, federation_id: str) -> Optional[float]:
    rows = [r for (r,) in db.query(ShowDB.overall_rating).filter(
        ShowDB.federation_id == federation_id, ShowDB.is_completed.is_(True), ShowDB.overall_rating.isnot(None),
    ).order_by(ShowDB.game_date.desc(), ShowDB.id).limit(4)]
    return round(sum(rows) / len(rows), 2) if rows else None


def standing(db: Session, fed: GameFederationDB, subject_id: Optional[str] = None) -> Dict[str, Any]:
    """Where the promotion (and the wrestler a decision is about) stands today."""
    out: Dict[str, Any] = {"budget": round(fed.budget or 0), "prestige": fed.prestige or 0,
                           "rating": _recent_rating(db, fed.id)}
    wrestler = db.get(GameWrestlerDB, subject_id) if subject_id else None
    if wrestler is not None:
        out["popularity"], out["morale"] = wrestler.popularity or 0, wrestler.morale or 0
    return out


def record(db: Session, world: WorldDB, fed: GameFederationDB, *, kind: str, headline: str,
           reason: Optional[str] = None, options: Optional[List[Dict[str, Any]]] = None, source: str = "guidance",
           status: str = "done", weight: int = 1, subject_id: Optional[str] = None,
           answer_by: Optional[str] = None) -> FranchiseDecisionDB:
    tick = world.current_tick or 0
    last = db.query(func.max(FranchiseDecisionDB.seq)).filter(
        FranchiseDecisionDB.federation_id == fed.id, FranchiseDecisionDB.tick == tick).scalar()
    found = FranchiseDecisionDB(
        world_id=world.id, federation_id=fed.id, tick=tick, seq=(last or 0) + 1, game_date=world.current_game_date,
        kind=kind, headline=headline[:500], reason=reason, options=options or [], source=source, status=status,
        weight=weight, subject_id=subject_id, answer_by=answer_by,
        before=standing(db, fed, subject_id) if weight >= MATTERS else None,
    )
    db.add(found)
    db.flush()
    return found


def _money(amount: float) -> str:
    return f"-${abs(amount):,.0f}" if amount < 0 else f"${amount:,.0f}"


def _wrestler_record(db: Session, federation_id: str, wrestler_id: str, since: str, until: str) -> tuple:
    rows = db.query(MatchParticipantDB.is_winner, func.count(MatchParticipantDB.id)).join(
        MatchDB, MatchDB.id == MatchParticipantDB.match_id,
    ).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
        ShowDB.federation_id == federation_id, MatchDB.is_completed.is_(True),
        MatchParticipantDB.wrestler_id == wrestler_id, MatchParticipantDB.role == "competitor",
        ShowDB.game_date >= since, ShowDB.game_date <= until,
    ).group_by(MatchParticipantDB.is_winner).all()
    counts = {bool(k): int(n) for k, n in rows}
    return counts.get(True, 0), counts.get(False, 0)


def outcome_line(db: Session, fed: GameFederationDB, row: FranchiseDecisionDB, today: str) -> str:
    before, now = row.before or {}, standing(db, fed, row.subject_id)
    bits = []
    wrestler = db.get(GameWrestlerDB, row.subject_id) if row.subject_id else None
    if wrestler is not None and "popularity" in before:
        wins, losses = _wrestler_record(db, fed.id, wrestler.id, row.game_date, today)
        if not wrestler.is_active:
            bits.append(f"{wrestler.name} is no longer wrestling")
        elif wins or losses:
            bits.append(f"{wrestler.name} went {wins}-{losses}, popularity {before['popularity']} to {now['popularity']}")
        else:
            bits.append(f"{wrestler.name} didn't wrestle, popularity {before['popularity']} to {now['popularity']}")
    if row.kind in MONEY_KINDS or not bits:
        bits.append(f"money went from {_money(before.get('budget', 0))} to {_money(now['budget'])}")
    if before.get("rating") is not None and now["rating"] is not None:
        bits.append(f"shows went from {before['rating']:.1f} to {now['rating']:.1f} stars")
    text = ", ".join(bits)
    return f"{text[0].upper()}{text[1:]} over eight weeks."


def settle_outcomes(db: Session, world: WorldDB, fed: GameFederationDB) -> int:
    """Write what came of decisions made eight weeks ago or more, and drop old routine ones."""
    today = world.current_game_date
    due = db.query(FranchiseDecisionDB).filter(
        FranchiseDecisionDB.federation_id == fed.id, FranchiseDecisionDB.status == "done",
        FranchiseDecisionDB.weight >= MATTERS, FranchiseDecisionDB.outcome.is_(None),
        FranchiseDecisionDB.game_date <= after(today, -OUTCOME_DAYS),
    ).order_by(FranchiseDecisionDB.tick, FranchiseDecisionDB.seq).all()
    for row in due:
        row.outcome, row.outcome_on = outcome_line(db, fed, row, today), today
    db.query(FranchiseDecisionDB).filter(
        FranchiseDecisionDB.federation_id == fed.id, FranchiseDecisionDB.weight < MATTERS,
        FranchiseDecisionDB.status != "waiting", FranchiseDecisionDB.game_date < after(today, -KEEP_ROUTINE_DAYS),
    ).delete(synchronize_session=False)
    return len(due)


def serialize(row: FranchiseDecisionDB) -> Dict[str, Any]:
    return {
        "id": row.id, "game_date": row.game_date, "tick": row.tick, "kind": row.kind, "source": row.source,
        "status": row.status, "headline": row.headline, "reason": row.reason, "weight": row.weight,
        "options": [{k: v for k, v in o.items() if k not in ("move", "params")} for o in row.options or []],
        "outcome": row.outcome, "outcome_on": row.outcome_on, "answer_by": row.answer_by,
    }


def recent(db: Session, federation_id: str, *, limit: int = 40, min_weight: int = 1,
           since_tick: Optional[int] = None, until_tick: Optional[int] = None) -> List[FranchiseDecisionDB]:
    q = db.query(FranchiseDecisionDB).filter(
        FranchiseDecisionDB.federation_id == federation_id, FranchiseDecisionDB.weight >= min_weight)
    if since_tick is not None:
        q = q.filter(FranchiseDecisionDB.tick > since_tick)
    if until_tick is not None:
        q = q.filter(FranchiseDecisionDB.tick <= until_tick)
    return q.order_by(FranchiseDecisionDB.tick.desc(), FranchiseDecisionDB.seq.desc()).limit(limit).all()


def waiting(db: Session, federation_id: str) -> List[FranchiseDecisionDB]:
    return db.query(FranchiseDecisionDB).filter(
        FranchiseDecisionDB.federation_id == federation_id, FranchiseDecisionDB.status == "waiting",
    ).order_by(FranchiseDecisionDB.answer_by, FranchiseDecisionDB.seq).all()
