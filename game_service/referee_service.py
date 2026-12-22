"""Referees: each promotion's officials, and who works each match.

A promotion's roster is made the first time it's needed: six to ten
referees with made-up names, at least one of each kind (strict, lenient,
slow count; see ``core_engine.referees``). Everything is worked out from the
promotion's name, never from ids or ``random``, so two worlds from one seed,
or a branch replaying its parent, get the same referees.

Unless one has been picked for it, a match gets one of the promotion's active
referees, chosen from the show's name and date and the match's place on the
card, and the choice is saved on the match.
"""

from __future__ import annotations

import hashlib
from typing import Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from core_engine import referees
from models.game_models import GameFederationDB, MatchDB, RefereeDB, ShowDB

MIN_REFS, MAX_REFS = 6, 10
FIRST = ("Earl", "Charles", "Danny", "Mike", "Aubrey", "Jessika", "Rod", "Tim", "Nick", "Marty", "Dana", "Sal",
         "Paul", "Bryce", "Shawn", "Lola", "Gil", "Rosa", "Vic", "Tommy")
LAST = ("Hebner", "Robinson", "Davis", "Chioda", "Edwards", "Carr", "Zapata", "White", "Patrick", "Garner",
        "Brooks", "Rios", "Keller", "Morrow", "Bennett", "Cruz", "Dunn", "Ortega", "Vance", "Quinn")


def _h(*parts: str) -> int:
    return int.from_bytes(hashlib.sha256(":".join(parts).encode()).digest()[:8], "big")


def ensure_roster(db: Session, fed: GameFederationDB) -> List[RefereeDB]:
    rows = (db.query(RefereeDB).filter(RefereeDB.federation_id == fed.id)
            .order_by(RefereeDB.created_at, RefereeDB.name).all())
    if rows:
        return rows
    key = fed.name or ""
    count = MIN_REFS + _h("refs", key) % (MAX_REFS - MIN_REFS + 1)
    taken = {n for (n,) in db.query(RefereeDB.name).filter(RefereeDB.world_id == fed.world_id)}
    start = _h("traits", key) % len(referees.TRAITS)
    made = []
    for i in range(count):
        n = 0
        while True:
            name = f"{FIRST[_h('first', key, str(i), str(n)) % len(FIRST)]} " \
                   f"{LAST[_h('last', key, str(i), str(n)) % len(LAST)]}"
            if name not in taken or n > 50:
                break
            n += 1
        taken.add(name)
        ref = RefereeDB(world_id=fed.world_id, federation_id=fed.id, name=name,
                        trait=referees.TRAITS[(start + i) % len(referees.TRAITS)], is_active=True)
        db.add(ref)
        made.append(ref)
    db.flush()
    return made


def for_match(db: Session, match: MatchDB, show: Optional[ShowDB], position: Optional[int] = None) -> Optional[RefereeDB]:
    """The referee working this match, picking and saving one if none was chosen."""
    if match.referee_id:
        ref = db.get(RefereeDB, match.referee_id)
        if ref is not None and ref.is_active:
            return ref
    if show is None:
        return None
    fed = db.get(GameFederationDB, show.federation_id)
    if fed is None:
        return None
    active = [r for r in ensure_roster(db, fed) if r.is_active]
    if not active:
        return None
    pick = _h("assign", fed.name or "", show.name or "", show.game_date or "", str(position or 0))
    ref = sorted(active, key=lambda r: (r.name, r.trait))[pick % len(active)]
    match.referee_id = ref.id
    return ref


def listing(db: Session, fed: GameFederationDB) -> Dict:
    refs = ensure_roster(db, fed)
    worked = dict(db.query(MatchDB.referee_id, func.count()).filter(
        MatchDB.referee_id.in_([r.id for r in refs]), MatchDB.is_completed.is_(True))
        .group_by(MatchDB.referee_id).all()) if refs else {}
    return {"federation_id": fed.id, "referees": [
        {"id": r.id, "name": r.name, "trait": r.trait, "label": referees.LABELS.get(r.trait, r.trait),
         "active": bool(r.is_active), "matches": int(worked.get(r.id, 0))} for r in refs]}


def assign(db: Session, match: MatchDB, federation_id: str, referee_id: str) -> RefereeDB:
    """A promoter picks who referees a match: one of their own active referees."""
    ref = db.get(RefereeDB, referee_id)
    if ref is None or ref.federation_id != federation_id:
        raise ValueError("That referee doesn't work for your promotion")
    if not ref.is_active:
        raise ValueError(f"{ref.name} isn't working shows right now")
    match.referee_id = ref.id
    return ref


def _experience(db: Session, refs: List[RefereeDB]) -> Dict[str, int]:
    if not refs:
        return {}
    return dict(db.query(MatchDB.referee_id, func.count()).filter(
        MatchDB.referee_id.in_([r.id for r in refs]), MatchDB.is_completed.is_(True))
        .group_by(MatchDB.referee_id).all())


def assign_by_importance(db: Session, show: ShowDB, matches: List[MatchDB]) -> List[str]:
    """An AI booker puts its most experienced referees on the matches that matter.

    ``matches`` is the card in running order. The main event and title
    matches, most important first, get the active referees who have worked
    the most matches (ties by name); the rest keep the usual pick. A match
    that already has a referee is left alone. Returns the names assigned.
    """
    fed = db.get(GameFederationDB, show.federation_id)
    if fed is None or not matches:
        return []
    active = [r for r in ensure_roster(db, fed) if r.is_active]
    if not active:
        return []
    worked = _experience(db, active)
    ranked = sorted(active, key=lambda r: (-worked.get(r.id, 0), r.name))
    main = matches[-1]
    important = [main] + [m for m in reversed(matches[:-1]) if m.is_title_match]
    names = []
    for match, ref in zip(important, ranked):
        if match.referee_id:
            continue
        match.referee_id = ref.id
        names.append(ref.name)
    return names
