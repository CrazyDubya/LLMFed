"""Contested moves between promotions in the same world.

When promotions go after the same wrestler on the same day, the better offer
wins: the higher weekly salary, then the more prestigious promotion, then
whoever asked first. The others are told only that another promotion made a
better offer, never what it was.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Iterable, List, Optional, Sequence

from sqlalchemy.orm import Session

from models.federation_models import GameFederationDB

OUTBID = "Another promotion made a better offer."

_EPOCH = datetime.min


def offer_rank(salary: Optional[float], prestige: Optional[int], asked_at: Optional[datetime], tiebreak: str) -> tuple:
    """Sort key that puts the winning offer first: pay, then prestige, then time."""
    return (-(salary or 0.0), -(prestige or 0), asked_at or _EPOCH, tiebreak or "")


def _prestige(db: Session, world_id: str, federation_ids: Iterable[Optional[str]]) -> Dict[str, int]:
    ids = {fed_id for fed_id in federation_ids if fed_id}
    if not ids:
        return {}
    rows = db.query(GameFederationDB.id, GameFederationDB.prestige).filter(
        GameFederationDB.world_id == world_id, GameFederationDB.id.in_(ids),
    ).all()
    return {fed_id: prestige or 0 for fed_id, prestige in rows}


def _signing_salary(db: Session, action) -> float:
    from game_service import asking_price
    from models.game_models import GameWrestlerDB

    data = action.action_data or {}
    try:
        if data.get("salary_weekly") is not None:
            return float(data["salary_weekly"])
        wrestler = db.get(GameWrestlerDB, data.get("wrestler_id"))
        return asking_price.of(wrestler) if wrestler is not None else 0.0
    except (TypeError, ValueError, OverflowError):
        return 0.0


def signing_target(action) -> Optional[str]:
    """The wrestler a queued action tries to sign, if it is a signing."""
    if action.action_type != "sign_wrestler":
        return None
    return (action.action_data or {}).get("wrestler_id")


def order_actions(db: Session, world_id: str, actions: Sequence) -> List:
    """Put a day's queued player actions in the order they should run.

    Actions run in the order they were asked for, except that signings of the
    same wrestler swap places among themselves so the best offer runs first
    and the others then find the wrestler taken.
    """
    ordered = sorted(actions, key=lambda a: (a.submitted_at or _EPOCH, a.id or ""))
    groups: Dict[str, List[int]] = {}
    for index, action in enumerate(ordered):
        wrestler_id = signing_target(action)
        if wrestler_id:
            groups.setdefault(wrestler_id, []).append(index)
    contested = [slots for slots in groups.values() if len(slots) > 1]
    if not contested:
        return ordered
    prestige = _prestige(db, world_id, (
        (ordered[i].action_data or {}).get("federation_id") for slots in contested for i in slots
    ))
    for slots in contested:
        ranked = sorted((ordered[i] for i in slots), key=lambda a: offer_rank(
            _signing_salary(db, a), prestige.get((a.action_data or {}).get("federation_id")), a.submitted_at, a.id,
        ))
        for slot, action in zip(slots, ranked):
            ordered[slot] = action
    return ordered


def rank_offers(db: Session, world_id: str, offers: Sequence) -> List:
    """Talent offers grouped by wrestler, each group best offer first.

    Groups keep the order in which their wrestler first appears. Someone here for fame or a
    legacy counts a famous promotion as extra pay (``drive_service``).
    """
    from game_service import drive_service
    drives = drive_service.of_wrestlers(db, (offer.wrestler_id for offer in offers))
    prestige = _prestige(db, world_id, (offer.federation_id for offer in offers))
    first_seen: Dict[str, int] = {}
    for index, offer in enumerate(offers):
        first_seen.setdefault(offer.wrestler_id, index)
    return sorted(offers, key=lambda o: (first_seen[o.wrestler_id], offer_rank(
        drive_service.pay_worth(drives.get(o.wrestler_id, drive_service.NEUTRAL), o.salary_offered,
                                prestige.get(o.federation_id)), prestige.get(o.federation_id), o.created_at, o.id,
    )))
