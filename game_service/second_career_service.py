"""Life after the ring: a retired wrestler comes back in another job.

Four weeks after an AI wrestler retires they decide whether they miss it
(:data:`MISSES_IT` do). The promotion they last worked for hears first, and
they say which jobs would suit them, from what they were good at:

- **Commentator:** takes the second chair on that promotion's booth.
- **Manager:** a manager like any other, with their own voice and cunning.
- **Trainer:** head coach at the promotion's school, if it has one with no coach.
- **Referee:** joins the promotion's referees.
- **Road agent:** lays out matches (player promotions with room for one).

A promoter has four weeks to answer. AI promotions say yes to the best fit on
the spot. If the answer is no, or never comes, they stay home for good.
Nothing here costs money but the work they then do. A wrestler somebody
played is left alone, and so is anybody who found a job on their own.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import road_agent_service, rng, world_notes
from models.defaults import unless_none
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, RefereeDB, SchoolDB, WorldDB, WrestlerStatsDB,
)
from models.ids import stable_key

KEY = "second_careers"
REST_DAYS, LATEST_DAYS, ANSWER_DAYS = 28, 120, 28
MISSES_IT = 0.7
JOBS = {"commentator": "commentator", "manager": "manager", "trainer": "head coach at the school",
        "referee": "referee", "road_agent": "road agent"}


class SecondCareerError(ValueError):
    """Can't be done; the text says why."""


def _all(db: Session, world_id: str) -> Dict[str, Dict[str, Any]]:
    return {wid: dict(row) for wid, row in world_notes.load(db, world_id, KEY).items()}


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _open_school(db: Session, federation_id: str) -> Optional[SchoolDB]:
    return db.query(SchoolDB).filter(SchoolDB.federation_id == federation_id, SchoolDB.coach_id.is_(None)).first()


def jobs_for(db: Session, wrestler: GameWrestlerDB, fed: GameFederationDB) -> List[str]:
    """What they could do at this promotion, the best fit first. Anybody can learn to count to three."""
    from game_service.school_service import MENTOR_MIN_PSYCHOLOGY

    stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id).first()
    talk, charm, reads = ((stats.mic_skill or 0), (stats.charisma or 0), (stats.psychology or 0)) if stats else (0, 0, 0)
    fits = {"referee": 45}
    if talk >= 55:
        fits["commentator"] = talk
    if charm >= 60 and talk >= 45:
        fits["manager"] = round((charm + talk) / 2)
    if reads >= MENTOR_MIN_PSYCHOLOGY and _open_school(db, fed.id) is not None:
        fits["trainer"] = reads + 5
    if not fed.is_npc and reads >= road_agent_service.LEAST_PSYCHOLOGY:
        hired = road_agent_service._all(db, fed.world_id)
        if len(hired.get(fed.id, [])) < road_agent_service.MOST:
            fits["road_agent"] = reads
    return sorted(fits, key=lambda job: (-fits[job], job))


def _start(db: Session, world: WorldDB, fed: GameFederationDB, w: GameWrestlerDB, job: str, log_event: Callable) -> str:
    """Put them to work. Returns the line that says so."""
    if job == "commentator":
        from game_service.commentary_service import team_for_federation
        team = team_for_federation(fed)
        fed.commentary_team = {**team, "color": {
            **team["color"], "name": w.name, "lean": "heel" if w.alignment == "heel" else "face"}}
    elif job == "manager":
        from game_service.manager_service import create_manager
        side = w.alignment if w.alignment in ("face", "heel", "tweener") else "face"
        manager = create_manager(db, world.id, w.name, alignment=side, archetype="old_school", federation_id=fed.id,
                                 gender=w.gender or "male", catchphrase=w.catchphrase, commit=False)
        stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=w.id).first()
        if stats is not None:
            manager.charisma, manager.mic_skill = unless_none(stats.charisma, 50), unless_none(stats.mic_skill, 50)
    elif job == "trainer":
        school = _open_school(db, fed.id)
        if school is None:
            raise SecondCareerError("Your school has a coach already.")
        school.coach_id = w.id
    elif job == "referee":
        from core_engine import referees
        from game_service import referee_service
        referee_service.ensure_roster(db, fed)
        trait = referees.TRAITS[int(stable_key(w.id).encode().hex(), 16) % len(referees.TRAITS)]
        db.add(RefereeDB(world_id=world.id, federation_id=fed.id, name=w.name, trait=trait, is_active=True))
    else:
        road_agent_service.hire(db, world, fed.id, w.id, lambda *_a, **_k: None)
    db.flush()
    line = f"{w.name} is back at {fed.name}, as a {JOBS[job]}." if job != "trainer" else f"{w.name} is back at {fed.name}, as {JOBS[job]}."
    log_event("second_career", line, [w.id, fed.id], 6)
    return line


def _working(db: Session, world_id: str) -> set:
    """The retired who already found something to do."""
    coaches = {c for (c,) in db.query(SchoolDB.coach_id).filter(SchoolDB.world_id == world_id, SchoolDB.coach_id.isnot(None))}
    return coaches | {a["id"] for hired in road_agent_service._all(db, world_id).values() for a in hired}


def _last_home(db: Session, wrestler_id: str) -> Optional[GameFederationDB]:
    return db.query(GameFederationDB).join(ContractDB, ContractDB.federation_id == GameFederationDB.id).filter(
        ContractDB.wrestler_id == wrestler_id, GameFederationDB.is_active.is_(True)).order_by(
        ContractDB.end_date.desc(), ContractDB.start_date.desc()).first()


def tick(db: Session, world: WorldDB, today: str, log_event: Callable, private: Callable) -> List[str]:
    """Mondays: who misses it, and offers that ran out."""
    careers, lines, changed = _all(db, world.id), [], False
    for row in careers.values():
        if row["status"] == "asking" and row["answer_by"] < today:
            row["status"], changed = "home", True
    rested = db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(False), GameWrestlerDB.is_npc.is_(True),
        GameWrestlerDB.retirement_date <= _after(today, -REST_DAYS), GameWrestlerDB.retirement_date >= _after(today, -LATEST_DAYS)).all()
    rested = [w for w in rested if w.id not in careers]
    busy = _working(db, world.id) if rested else set()
    for w in sorted(rested, key=lambda w: (w.retirement_date, stable_key(w.id))):
        changed = True
        fed = _last_home(db, w.id)
        with rng.seeded(rng.world_seed(world), f"second_career:{stable_key(w.id)}", world.id):
            misses_it = random.random() < MISSES_IT
            jobs = jobs_for(db, w, fed) if fed is not None else []
            if fed is None or w.id in busy or not misses_it:
                careers[w.id] = {"name": w.name, "status": "home", "since": today}
                continue
            row = {"name": w.name, "federation_id": fed.id, "federation": fed.name, "since": today}
            if fed.is_npc:
                lines.append(_start(db, world, fed, w, jobs[0], log_event))
                careers[w.id] = {**row, "status": "working", "job": jobs[0]}
            else:
                careers[w.id] = {**row, "status": "asking", "jobs": jobs[:3], "answer_by": _after(today, ANSWER_DAYS)}
                private(f"{w.name} misses it, and would come back as something other than a wrestler. "
                        f"They'd like an answer by {_after(today, ANSWER_DAYS)}.", federation_ids=[fed.id])
    if changed:
        world_notes.save(db, world.id, KEY, careers)
    return lines


def answer(db: Session, world: WorldDB, federation_id: str, wrestler_id: str, job: Optional[str], log_event: Callable) -> None:
    """Bring them back in one of the jobs they'd take, or say no with None."""
    careers = _all(db, world.id)
    row = careers.get(wrestler_id)
    if row is None or row["status"] != "asking" or row["federation_id"] != federation_id:
        raise SecondCareerError("They aren't waiting on you for an answer.")
    if job is None:
        row["status"] = "home"
    else:
        if job not in row["jobs"]:
            raise SecondCareerError("They don't want that job.")
        fed, w = db.get(GameFederationDB, federation_id), db.get(GameWrestlerDB, wrestler_id)
        _start(db, world, fed, w, job, log_event)
        row.update(status="working", job=job, since=world.current_game_date)
    world_notes.save(db, world.id, KEY, careers)


def of(db: Session, wrestler: GameWrestlerDB) -> Optional[Dict[str, Any]]:
    """What a retired wrestler does now, for their page."""
    if wrestler.is_active:
        return None
    row = _all(db, wrestler.world_id).get(wrestler.id)
    if row is None or row["status"] != "working":
        return None
    return {"job": JOBS[row["job"]], "federation": row["federation"], "since": row["since"]}


def view(db: Session, world: WorldDB, federation_id: str) -> Dict[str, Any]:
    """Who's waiting for your answer, and who came back to work for you."""
    mine = sorted(((wid, r) for wid, r in _all(db, world.id).items() if r.get("federation_id") == federation_id),
                  key=lambda x: (x[1]["since"], x[1]["name"]))
    return {
        "asking": [{"id": wid, "name": r["name"], "answer_by": r["answer_by"],
                    "jobs": [{"id": j, "label": JOBS[j]} for j in r["jobs"]]} for wid, r in mine if r["status"] == "asking"],
        "working": [{"id": wid, "name": r["name"], "job": JOBS[r["job"]], "since": r["since"]}
                    for wid, r in mine if r["status"] == "working"],
    }

