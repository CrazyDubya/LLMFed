"""Mentorship: a veteran takes a rookie under their wing and teaches what they do best.

A great flier teaches flying and a great talker teaches talking: the skill is
the mentor's best one that the rookie can still learn from them. Each week (on
the lifecycle Thursday) every active pairing raises the rookie's skill by one,
up to a cap: five below the mentor's own and never above ``SKILL_CAP``. A
rookie who reaches the cap graduates and the pairing ends; so does a pairing
where either one has left the promotion.

Promoters pick pairings themselves; AI promotions keep assigning their own
(wrestler_lifecycle_service.auto_assign_mentors). One rookie per mentor and
one mentor per rookie.
"""
from __future__ import annotations

from typing import Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import lifecycle_constants as LC
from models.defaults import unless_none
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MentorshipDB, WrestlerStatsDB,
)

# What can be taught, and what to call it. A tie goes to the earlier one.
SKILLS: Dict[str, str] = {
    "psychology": "ring psychology", "technical": "technical wrestling", "aerial": "flying", "brawling": "brawling",
    "submission": "submissions", "selling": "selling", "mic_skill": "talking",
}
SKILL_CAP = 80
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


def cap_for(mentor_level: Optional[int]) -> int:
    return max(0, min(SKILL_CAP, int(unless_none(mentor_level, 50)) - CAP_BELOW_MENTOR))


def level(stats: Optional[WrestlerStatsDB], skill: str) -> int:
    value = getattr(stats, skill, None) if stats is not None else None
    return 50 if value is None else int(value)


def teaches(stats: Optional[WrestlerStatsDB]) -> List[str]:
    """The skills this veteran is good enough at to pass on, best first."""
    order = list(SKILLS)
    good = [s for s in order if stats is not None and level(stats, s) >= LC.MENTOR_MIN_SKILL]
    return sorted(good, key=lambda s: (-level(stats, s), order.index(s)))


def lesson(mentor: Optional[WrestlerStatsDB], protege: Optional[WrestlerStatsDB]) -> Optional[str]:
    """The mentor's best skill that this rookie can still learn from them."""
    return next((s for s in teaches(mentor) if level(protege, s) < cap_for(level(mentor, s))), None)


def make(db: Session, fed: GameFederationDB, mentor_id: str, protege_id: str, game_date: str,
         skill: str, stats: WrestlerStatsDB) -> MentorshipDB:
    bonus = (level(stats, skill) + level(stats, "work_ethic")) / LC.MENTOR_BONUS_DIVISOR
    m = MentorshipDB(world_id=fed.world_id, federation_id=fed.id, mentor_id=mentor_id, protege_id=protege_id,
                     started_date=game_date, skill_focus=skill, mentor_bonus=round(bonus, 2), is_active=True)
    db.add(m)
    return m


def skill_of(m: MentorshipDB) -> str:
    """What the pairing works on. One from before skills were taught worked on psychology."""
    return str(m.skill_focus) if m.skill_focus in SKILLS else "psychology"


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
        skill = skill_of(m)
        cap, current = cap_for(level(mentor, skill)), level(protege, skill)
        if current < cap:
            current = min(cap, current + WEEKLY_GAIN)
            setattr(protege, skill, current)
            out.append({"mentorship_id": m.id, "event": "learned", "skill": skill, "level": current})
        if current >= cap:
            _end(m, game_date)
            out.append({"mentorship_id": m.id, "event": "graduated"})
            if notify is not None:
                names = {w.id: w.name for w in db.query(GameWrestlerDB).filter(
                    GameWrestlerDB.id.in_([m.mentor_id, m.protege_id]))}
                notify(f"[MENTORSHIP] {names.get(m.protege_id, 'A rookie')} has learned all "
                       f"{names.get(m.mentor_id, 'their mentor')} can teach them about {SKILLS[skill]}.")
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
    if stats is None or not teaches(stats):
        raise MentorshipError(f"{mentor.name} needs a skill of {LC.MENTOR_MIN_SKILL} or more to teach.")
    busy = {x for m in active(db, fed.id) for x in (m.mentor_id, m.protege_id)}
    if mentor_id in busy or protege_id in busy:
        raise MentorshipError("One of them is already in a mentorship.")
    skill = lesson(stats, _stats(db, protege_id))
    if skill is None:
        raise MentorshipError(f"{protege.name} has nothing left to learn from {mentor.name}.")
    m = make(db, fed, mentor_id, protege_id, game_date, skill, stats)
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
        skill = skill_of(m)
        pairs.append({
            "id": m.id, "started": m.started_date,
            "mentor_id": m.mentor_id, "mentor": by_id[m.mentor_id].name if m.mentor_id in by_id else "Unknown",
            "protege_id": m.protege_id,
            "protege": by_id[m.protege_id].name if m.protege_id in by_id else "Unknown",
            "skill": skill, "skill_name": SKILLS[skill], "level": level(stats.get(m.protege_id), skill),
            "cap": cap_for(level(stats.get(m.mentor_id), skill)),
        })
    mentors = [{"id": w.id, "name": w.name, "teaches": [
                    {"skill": s, "name": SKILLS[s], "level": level(stats[w.id], s), "cap": cap_for(level(stats[w.id], s))}
                    for s in teaches(stats[w.id])]}
               for w in wrestlers if w.id not in busy and is_veteran(w) and teaches(stats.get(w.id))]
    rookies = [{"id": w.id, "name": w.name, "levels": {s: level(stats.get(w.id), s) for s in SKILLS}}
               for w in wrestlers if w.id not in busy and is_rookie(w)]
    return {"federation_id": fed.id, "pairs": pairs, "mentors": mentors, "rookies": rookies,
            "cap": SKILL_CAP}
