"""Mentorship: a veteran takes a rookie under their wing, and the rookie learns to tell a story.

Each week (on the lifecycle Thursday) every active pairing raises the rookie's
psychology by one, up to a cap: five below the mentor's own psychology and
never above ``PSYCHOLOGY_CAP``. A rookie who reaches the cap graduates and the
pairing ends; so does a pairing where either one has left the promotion.

Promoters pick pairings themselves; AI promotions keep assigning their own
(wrestler_lifecycle_service.auto_assign_mentors). One rookie per mentor and
one mentor per rookie.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import lifecycle_constants as LC
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MentorshipDB, WrestlerStatsDB,
)

PSYCHOLOGY_CAP = 80
CAP_BELOW_MENTOR = 5
WEEKLY_GAIN = 1
ROOKIE_YEARS = 2
VETERAN_YEARS = 8


class MentorshipError(ValueError):
    pass


def _stats(db: Session, wrestler_id: str) -> Optional[WrestlerStatsDB]:
    return db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id == wrestler_id).first()


def _roster_ids(db: Session, federation_id: str) -> set:
    return {c.wrestler_id for c in db.query(ContractDB.wrestler_id).filter(
        ContractDB.federation_id == federation_id, ContractDB.status == "active")}


def is_rookie(w: GameWrestlerDB) -> bool:
    return w.career_phase == "rookie" or (w.experience_years or 0) <= ROOKIE_YEARS


def is_veteran(w: GameWrestlerDB) -> bool:
    return w.career_phase in ("veteran", "declining") or (w.experience_years or 0) >= VETERAN_YEARS


def cap_for(mentor_psychology: Optional[int]) -> int:
    return max(0, min(PSYCHOLOGY_CAP, int(mentor_psychology or 50) - CAP_BELOW_MENTOR))


def active(db: Session, federation_id: str) -> List[MentorshipDB]:
    return (db.query(MentorshipDB)
            .filter(MentorshipDB.federation_id == federation_id, MentorshipDB.is_active.is_(True))
            .order_by(MentorshipDB.started_date, MentorshipDB.id).all())


def _end(m: MentorshipDB, game_date: str) -> None:
    m.is_active = False
    m.ended_date = game_date


def weekly(db: Session, fed: GameFederationDB, game_date: str, notify: Optional[Callable] = None) -> List[Dict]:
    """The week's lessons. Returns one row per pairing that moved, graduated or ended."""
    roster = _roster_ids(db, fed.id)
    out: List[Dict] = []
    for m in active(db, fed.id):
        if m.mentor_id not in roster or m.protege_id not in roster:
            _end(m, game_date)
            out.append({"mentorship_id": m.id, "event": "ended"})
            continue
        mentor, protege = _stats(db, m.mentor_id), _stats(db, m.protege_id)
        if mentor is None or protege is None:
            continue
        cap = cap_for(mentor.psychology)
        current = protege.psychology if protege.psychology is not None else 50
        if current < cap:
            protege.psychology = min(cap, current + WEEKLY_GAIN)
            out.append({"mentorship_id": m.id, "event": "learned", "psychology": protege.psychology})
        if (protege.psychology if protege.psychology is not None else 50) >= cap:
            _end(m, game_date)
            out.append({"mentorship_id": m.id, "event": "graduated"})
            if notify is not None:
                names = {w.id: w.name for w in db.query(GameWrestlerDB).filter(
                    GameWrestlerDB.id.in_([m.mentor_id, m.protege_id]))}
                notify(f"[MENTORSHIP] {names.get(m.protege_id, 'A rookie')} has learned all "
                       f"{names.get(m.mentor_id, 'their mentor')} can teach them.")
    return out


def assign(db: Session, fed: GameFederationDB, mentor_id: str, protege_id: str, game_date: str) -> MentorshipDB:
    """The promoter pairs a veteran with a rookie."""
    if mentor_id == protege_id:
        raise MentorshipError("Pick two different wrestlers.")
    roster = _roster_ids(db, fed.id)
    if mentor_id not in roster or protege_id not in roster:
        raise MentorshipError("Both must be signed to your promotion.")
    mentor, protege = db.get(GameWrestlerDB, mentor_id), db.get(GameWrestlerDB, protege_id)
    if mentor is None or protege is None:
        raise MentorshipError("Both must be signed to your promotion.")
    if not is_veteran(mentor):
        raise MentorshipError(f"{mentor.name} isn't a veteran yet.")
    if not is_rookie(protege):
        raise MentorshipError(f"{protege.name} is past the rookie stage.")
    stats = _stats(db, mentor_id)
    if stats is None or (stats.psychology or 0) < LC.MENTOR_MIN_PSYCHOLOGY:
        raise MentorshipError(f"{mentor.name} needs psychology of {LC.MENTOR_MIN_PSYCHOLOGY} or more to teach.")
    busy = {x for m in active(db, fed.id) for x in (m.mentor_id, m.protege_id)}
    if mentor_id in busy or protege_id in busy:
        raise MentorshipError("One of them is already in a mentorship.")
    bonus = ((stats.psychology or 50) + (stats.work_ethic or 50)) / LC.MENTOR_BONUS_DIVISOR
    m = MentorshipDB(world_id=fed.world_id, federation_id=fed.id, mentor_id=mentor_id, protege_id=protege_id,
                     started_date=game_date, skill_focus=mentor.finisher_type or "technical",
                     mentor_bonus=round(bonus, 2), is_active=True)
    db.add(m)
    db.flush()
    return m


def end(db: Session, fed: GameFederationDB, mentorship_id: str, game_date: str) -> MentorshipDB:
    m = db.get(MentorshipDB, mentorship_id)
    if m is None or m.federation_id != fed.id:
        raise MentorshipError("That mentorship isn't at your promotion.")
    if not m.is_active:
        raise MentorshipError("That mentorship has already ended.")
    _end(m, game_date)
    return m


def overview(db: Session, fed: GameFederationDB) -> Dict:
    """Current pairings, and who could teach or learn."""
    roster = _roster_ids(db, fed.id)
    wrestlers = (db.query(GameWrestlerDB).filter(GameWrestlerDB.id.in_(roster), GameWrestlerDB.is_active.is_(True))
                 .order_by(GameWrestlerDB.name).all()) if roster else []
    by_id = {w.id: w for w in wrestlers}
    stats = {s.wrestler_id: s for s in db.query(WrestlerStatsDB).filter(WrestlerStatsDB.wrestler_id.in_(roster))} \
        if roster else {}
    pairs, busy = [], set()
    for m in active(db, fed.id):
        busy.update({m.mentor_id, m.protege_id})
        mentor_stats, protege_stats = stats.get(m.mentor_id), stats.get(m.protege_id)
        pairs.append({
            "id": m.id, "started": m.started_date,
            "mentor_id": m.mentor_id, "mentor": by_id[m.mentor_id].name if m.mentor_id in by_id else "Unknown",
            "protege_id": m.protege_id,
            "protege": by_id[m.protege_id].name if m.protege_id in by_id else "Unknown",
            "psychology": protege_stats.psychology if protege_stats else None,
            "cap": cap_for(mentor_stats.psychology if mentor_stats else None),
        })
    mentors = [{"id": w.id, "name": w.name, "psychology": stats[w.id].psychology}
               for w in wrestlers if w.id not in busy and is_veteran(w) and w.id in stats
               and (stats[w.id].psychology or 0) >= LC.MENTOR_MIN_PSYCHOLOGY]
    rookies = [{"id": w.id, "name": w.name, "psychology": stats[w.id].psychology if w.id in stats else None}
               for w in wrestlers if w.id not in busy and is_rookie(w)]
    return {"federation_id": fed.id, "pairs": pairs, "mentors": mentors, "rookies": rookies,
            "cap": PSYCHOLOGY_CAP}
