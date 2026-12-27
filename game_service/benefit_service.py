"""Benefit shows: a night whose gate goes to a hurt wrestler or a cause.

A promoter can make any of their upcoming TV or house shows a benefit, once
every :data:`WAIT_DAYS` days. The whole gate is given away, so the night loses
money. What comes back is people:

- everyone on the card: +3 morale and +2 loyalty; the rest of the roster +1 morale;
- the wrestler it's for: +15 morale and +10 loyalty;
- fans who follow the promotion get more loyal, by up to 3 points, more for a
  cause than for a wrestler and more the better the crowd.

Not a pay-per-view (too much of it isn't the gate) or a joint show (half the
gate is somebody else's). The plan and what was given are a per-world note.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import promoter_deal_service, world_notes
from models.defaults import unless_none
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB, WrestlerStatsDB,
)

KEY = "benefits"
WAIT_DAYS, KEPT = 91, 20
CAUSES = {"children": "the children's hospital", "flood": "families hit by the flood", "gym": "the town's youth gym",
          "old_hands": "retired wrestlers in need"}
CARD, REST, THEM = {"morale": 3, "loyalty": 2}, {"morale": 1, "loyalty": 0}, {"morale": 15, "loyalty": 10}


class BenefitError(ValueError):
    """Can't be done; the text says why."""


def _all(db: Session, world_id: str) -> Dict[str, Dict[str, Any]]:
    return {k: dict(v) for k, v in world_notes.load(db, world_id, KEY).items()}


def _roster(db: Session, federation_id: str) -> List[GameWrestlerDB]:
    return db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True)).order_by(
        GameWrestlerDB.name).all()


def _wait(benefits: Dict[str, Dict[str, Any]], federation_id: str, show: ShowDB) -> Optional[str]:
    """The first day another benefit is all right, if this show is too close to one."""
    day = date.fromisoformat(show.game_date)
    for sid, b in benefits.items():
        if b["federation_id"] == federation_id and sid != show.id and abs((day - date.fromisoformat(b["date"])).days) < WAIT_DAYS:
            return (date.fromisoformat(b["date"]) + timedelta(days=WAIT_DAYS)).isoformat()
    return None


def plan(db: Session, show: ShowDB, *, wrestler_id: Optional[str] = None, cause: Optional[str] = None) -> None:
    """Make an upcoming show a benefit, or call it off with neither."""
    benefits = _all(db, show.world_id)
    if show.is_completed or show.is_canceled:
        raise BenefitError("That show is over.")
    if wrestler_id is None and cause is None:
        if benefits.pop(show.id, None) is None:
            raise BenefitError("That show isn't a benefit.")
        world_notes.save(db, show.world_id, KEY, benefits)
        return
    if show.show_type == "ppv":
        raise BenefitError("A pay-per-view can't be a benefit. Pick a TV or a house show.")
    if promoter_deal_service.joint_deal(db, show.id) is not None:
        raise BenefitError("Half of a joint show's gate isn't yours to give.")
    wait = _wait(benefits, show.federation_id, show)
    if wait:
        raise BenefitError(f"One benefit every three months. The next can be from {wait}.")
    if wrestler_id is not None:
        hurt = next((w for w in _roster(db, show.federation_id) if w.id == wrestler_id and w.is_injured), None)
        if hurt is None:
            raise BenefitError("Pick somebody on your roster who's out hurt.")
        who = {"wrestler_id": hurt.id, "for": hurt.name}
    elif cause in CAUSES:
        who = {"wrestler_id": None, "for": CAUSES[cause]}
    else:
        raise BenefitError("Pick one of the causes.")
    benefits[show.id] = {**who, "federation_id": show.federation_id, "date": show.game_date, "given": None}
    world_notes.save(db, show.world_id, KEY, benefits)


def _lift(db: Session, people: List[GameWrestlerDB], by: Dict[str, int]) -> None:
    stats = {s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_([w.id for w in people]))}
    for w in people:
        w.morale = min(100, (50 if w.morale is None else w.morale) + by["morale"])
        if by["loyalty"] and w.id in stats:
            stats[w.id].loyalty = min(100, unless_none(stats[w.id].loyalty, 50) + by["loyalty"])


def on_show(db: Session, show: ShowDB, fed: Optional[GameFederationDB], log_event: Callable) -> List[str]:
    """After the bell: give the gate away and settle what came back."""
    benefits = _all(db, show.world_id)
    row = benefits.get(show.id)
    if row is None or fed is None or row["given"] is not None:
        return []
    gate = round(float(show.gate_revenue or 0), 2)
    fed.weekly_revenue = (fed.weekly_revenue or 0) - gate
    on_card = {wid for (wid,) in db.query(MatchParticipantDB.wrestler_id).join(
        MatchDB, MatchDB.id == MatchParticipantDB.match_id).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id == show.id, MatchDB.is_completed.is_(True))}
    roster = _roster(db, fed.id)
    _lift(db, [w for w in roster if w.id in on_card], CARD)
    _lift(db, [w for w in roster if w.id not in on_card and w.id != row["wrestler_id"]], REST)
    _lift(db, [w for w in roster if w.id == row["wrestler_id"]], THEM)
    base = fed.fan_base_snapshot
    if base and base.get("segments"):
        full = min(1.0, (show.attendance or 0) / (show.capacity or 5000))
        lift = (3.0 if row["wrestler_id"] is None else 2.0) * full
        fed.fan_base_snapshot = {**base, "segments": {
            name: {**seg, "loyalty": round(min(100.0, seg.get("loyalty", 50.0) + lift), 2)} for name, seg in base["segments"].items()}}
    row["given"] = gate
    done = sorted((k for k, b in benefits.items() if b["given"] is not None), key=lambda k: benefits[k]["date"])
    for old in done[:-KEPT]:
        benefits.pop(old)
    world_notes.save(db, show.world_id, KEY, benefits)
    line = f"{show.name} raised ${gate:,.0f} for {row['for']}."
    log_event("benefit_show", line, [fed.id] + ([row["wrestler_id"]] if row["wrestler_id"] else []), 6)
    db.flush()
    return [line]


def view(db: Session, world: WorldDB, show: ShowDB) -> Dict[str, Any]:
    """Whether this show is a benefit, who it could be for, and if it's too soon."""
    benefits = _all(db, world.id)
    row = benefits.get(show.id)
    possible = not show.is_completed and show.show_type != "ppv" and promoter_deal_service.joint_deal(db, show.id) is None
    return {
        "benefit": {"for": row["for"], "given": row["given"]} if row else None,
        "possible": possible, "wait_until": _wait(benefits, show.federation_id, show) if possible else None,
        "hurt": [{"id": w.id, "name": w.name} for w in _roster(db, show.federation_id) if w.is_injured] if possible else [],
        "causes": [{"id": k, "label": v} for k, v in CAUSES.items()],
    }
