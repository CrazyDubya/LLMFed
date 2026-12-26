"""Booker for hire: run a promotion that belongs to somebody else, for as long as they'll have you.

Start this way and the least prestigious computer-run promotion hires you on day one. You run it like
any promoter, but the owner's quarterly targets (game_service.owner_target_service) are now about
your job. Each graded quarter moves the owner's confidence and your name in the business. Let
confidence fall too low and you're warned, then out: the promotion goes back to being computer-run, with everything
you built, and you look for work.

Out of a job you can apply to three promotions at a time. They answer on Monday, by your name in the
business against their prestige, and every week you wait makes someone readier to take a chance. A
promotion that sacked you won't have you back for a year. Do well and bigger promotions come to you,
job or no job.

The state is one note per world, by user, so a branch still knows whose career it is. Your wages are
only a score: they come out of the promotion's money and there is nothing to spend them on.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import rng, world_notes
from models.game_models import GameFederationDB, OwnerTargetDB, PlayerActionDB, PlayerDB, PromoterDealDB, WorldDB
from models.ids import stable_key

KEY = "bookers"
CONFIDENCE, SACKED_BELOW, WARNED_BELOW = 60, 25, 40
NAME = 20
QUARTER = {"all": (15, 8), "most": (5, 3), "few": (-15, -3), "none": (-30, -6)}   # confidence, name
IN_DEBT = -15
SETTLING_DAYS = 45                        # a quarter you joined later than this isn't held against you
SACKED_NAME, QUIT_NAME = -8, -2
WAGE, WAGE_PER_PRESTIGE = 500, 30
APPLY, WAIT, LUCK = 3, 6, 10              # applications at once, what each week out of work is worth, and the dice
POACH_ODDS, POACH_AHEAD, OFFER_DAYS = 0.06, 10, 14
GRUDGE_DAYS, KEPT = 365, 30


def _load(db: Session, world_id: str) -> Dict[str, Any]:
    return world_notes.load(db, world_id, KEY)


def _save(db: Session, world_id: str, user_id: str, career: Dict[str, Any]) -> None:
    world_notes.save(db, world_id, KEY, {**_load(db, world_id), user_id: career})


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day[:10]) + timedelta(days=days)).isoformat()


def _days(start: str, end: str) -> int:
    return (date.fromisoformat(end[:10]) - date.fromisoformat(start[:10])).days


def _clamp(value: float) -> int:
    return int(max(0, min(100, value)))


def _player(db: Session, world_id: str, user_id: str) -> Optional[PlayerDB]:
    return db.query(PlayerDB).filter_by(world_id=world_id, user_id=user_id, player_type="promoter").first()


def open_jobs(db: Session, world_id: str) -> List[GameFederationDB]:
    """Computer-run promotions nobody is running."""
    run = {f for (f,) in db.query(PlayerDB.federation_id).filter(PlayerDB.world_id == world_id, PlayerDB.federation_id.isnot(None), PlayerDB.is_active.is_(True))}
    rows = db.query(GameFederationDB).filter(GameFederationDB.world_id == world_id, GameFederationDB.is_npc.is_(True), GameFederationDB.is_active.is_(True)).all()
    return sorted((f for f in rows if f.id not in run), key=lambda f: (f.prestige or 0, f.name, stable_key(f.id)))


def wage(fed: GameFederationDB) -> int:
    return WAGE + WAGE_PER_PRESTIGE * int(fed.prestige or 0)


def first_job(db: Session, world: WorldDB, player: PlayerDB) -> GameFederationDB:
    """A new career: the least prestigious promotion takes you on. Called as the player is made."""
    jobs = open_jobs(db, world.id)
    if (world.world_config or {}).get("scenario"):
        raise ValueError("Scenarios are played with a promotion of your own.")
    if not jobs:
        raise ValueError("No promotion in this world needs a booker.")
    career: Dict[str, Any] = {"name": NAME, "purse": 0, "job": None, "applied": [], "offers": [], "past": [], "out_since": None}
    _take(db, world, player, career, jobs[0], str(world.current_game_date))
    _save(db, world.id, player.user_id, career)
    return jobs[0]


def _take(db: Session, world: WorldDB, player: PlayerDB, career: Dict[str, Any], fed: GameFederationDB, today: str) -> None:
    fed.is_npc = False
    player.federation_id = fed.id
    career.update(applied=[], offers=[], out_since=None, job={"fed": fed.id, "since": today, "wage": wage(fed), "confidence": CONFIDENCE})
    # the owner's targets for this quarter are yours from today
    for row in db.query(OwnerTargetDB).filter_by(federation_id=fed.id, status="left"):
        if row.ends_on >= today:
            row.status, row.start_budget = "open", float(fed.budget or 0)
    db.flush()


def _go(db: Session, world: WorldDB, player: Optional[PlayerDB], career: Dict[str, Any], today: str, why: str) -> Optional[GameFederationDB]:
    """Clear the desk: the promotion is computer-run again."""
    job, fed = career["job"], db.get(GameFederationDB, career["job"]["fed"])
    career["past"] = [{"fed": job["fed"], "name": fed.name if fed else "A promotion that closed", "from": job["since"], "to": today, "why": why}, *career["past"]][:KEPT]
    career.update(job=None, out_since=today)
    if player is not None:
        player.federation_id = None
        for action in db.query(PlayerActionDB).filter_by(player_id=player.id, status="pending"):
            action.status, action.result = "failed", {"error": "You left the promotion before this was done."}
    if fed is None:
        return None
    fed.is_npc = True
    for row in db.query(OwnerTargetDB).filter_by(federation_id=fed.id, status="open"):
        row.status = "left"
    for deal in db.query(PromoterDealDB).filter(PromoterDealDB.world_id == world.id, PromoterDealDB.status.in_(("proposed", "awaiting_host")),
                                                (PromoterDealDB.proposer_federation_id == fed.id) | (PromoterDealDB.partner_federation_id == fed.id)):
        deal.status, deal.decided_on, deal.outcome = "withdrawn", today, "The booker left before it was settled."
    db.flush()
    return fed


# -- what you can do --------------------------------------------------------------------

def _career(db: Session, world: WorldDB, user_id: str) -> Dict[str, Any]:
    career = _load(db, world.id).get(user_id)
    if not career:
        raise ValueError("You own your promotion here, so there's no job to change.")
    return dict(career)


def apply(db: Session, world: WorldDB, user_id: str, federation_id: str) -> None:
    career = _career(db, world, user_id)
    if career["job"]:
        raise ValueError("You have a job. Resign first, or wait for somebody to come to you.")
    fed = next((f for f in open_jobs(db, world.id) if f.id == federation_id), None)
    if fed is None:
        raise ValueError("They aren't looking for a booker.")
    if _grudge(career, fed.id, str(world.current_game_date)):
        raise ValueError(f"{fed.name} sacked you less than a year ago.")
    if fed.id in career["applied"]:
        raise ValueError("You've already applied there.")
    if len(career["applied"]) >= APPLY:
        raise ValueError(f"{APPLY} applications at a time.")
    career["applied"] = [*career["applied"], fed.id]
    _save(db, world.id, user_id, career)


def accept(db: Session, world: WorldDB, user_id: str, federation_id: str, log_event: Callable) -> None:
    career, today = _career(db, world, user_id), str(world.current_game_date)
    offer = next((o for o in career["offers"] if o["fed"] == federation_id and o["until"] >= today), None)
    fed = next((f for f in open_jobs(db, world.id) if f.id == federation_id), None)
    if offer is None or fed is None:
        raise ValueError("That offer isn't open any more.")
    player = _player(db, world.id, user_id)
    if player is None:
        raise ValueError("You aren't in this world.")
    if career["job"]:
        _go(db, world, player, career, today, "left")
    _take(db, world, player, career, fed, today)
    career["job"]["wage"] = offer["wage"]
    _save(db, world.id, user_id, career)
    log_event("booker", f"{fed.name} has a new booker.", [fed.id], 6)


def resign(db: Session, world: WorldDB, user_id: str, log_event: Callable) -> None:
    career, today = _career(db, world, user_id), str(world.current_game_date)
    if not career["job"]:
        raise ValueError("You don't have a job to resign from.")
    fed = _go(db, world, _player(db, world.id, user_id), career, today, "resigned")
    career["name"] = _clamp(career["name"] + QUIT_NAME)
    _save(db, world.id, user_id, career)
    if fed is not None:
        log_event("booker", f"{fed.name}'s booker has resigned.", [fed.id], 6)


def _grudge(career: Dict[str, Any], fed_id: str, today: str) -> bool:
    return any(p["fed"] == fed_id and p["why"] == "sacked" and _days(p["to"], today) < GRUDGE_DAYS for p in career["past"])


# -- what the owners do -----------------------------------------------------------------

def tick(db: Session, world: WorldDB, today: str, log_event: Callable, tell: Callable) -> List[str]:
    """After the owners grade a quarter: judge the bookers. On Mondays: wages, answers and offers."""
    lines: List[str] = []
    monday = date.fromisoformat(today).weekday() == 0
    book = _load(db, world.id)
    for user_id in sorted(book):
        career, player = dict(book[user_id]), _player(db, world.id, user_id)
        if player is None or player.is_active is False:
            continue
        if career["job"]:
            lines += _judge(db, world, player, career, today, log_event, tell)
        if monday:
            _monday(db, world, player, career, today, tell)
        _save(db, world.id, user_id, career)
    return lines


def _judge(db: Session, world: WorldDB, player: PlayerDB, career: Dict[str, Any], today: str, log_event: Callable, tell: Callable) -> List[str]:
    job = career["job"]
    fed = db.get(GameFederationDB, job["fed"])
    if fed is None or not fed.is_active:
        _go(db, world, player, career, today, "closed")
        tell("[JOB] The promotion you worked for has closed.", player_ids=[player.id])
        return []
    for row in db.query(OwnerTargetDB).filter_by(federation_id=fed.id, status="graded", graded_on=today).order_by(OwnerTargetDB.ends_on):
        if _days(job["since"], row.ends_on) < SETTLING_DAYS:
            continue
        marks = [bool(t.get("met")) for t in ((row.results or {}).get("targets") or {}).values()]
        how = "all" if marks and all(marks) else "none" if not any(marks) else "most" if 2 * sum(marks) > len(marks) else "few"
        trust, name = QUARTER[how]
        if (fed.budget or 0) < 0:
            trust += IN_DEBT
        job["confidence"], career["name"] = _clamp(job["confidence"] + trust), _clamp(career["name"] + name)
    if job["confidence"] < SACKED_BELOW and not job.get("warned"):
        job["confidence"] = SACKED_BELOW        # nobody is sacked without a warning first
    if job["confidence"] < SACKED_BELOW:
        career["name"] = _clamp(career["name"] + SACKED_NAME)
        _go(db, world, player, career, today, "sacked")
        line = f"{fed.name} has sacked its booker."
        log_event("booker", line, [fed.id], 8)
        tell(f"[JOB] {fed.name}'s owner has let you go. Find your next job on your page.", player_ids=[player.id])
        return [line]
    if job["confidence"] < WARNED_BELOW and not job.get("warned"):
        job["warned"] = True
        tell(f"[JOB] {fed.name}'s owner is losing patience. Another bad quarter could cost you the job.", player_ids=[player.id])
    elif job["confidence"] >= WARNED_BELOW:
        job["warned"] = False
    return []


def _monday(db: Session, world: WorldDB, player: PlayerDB, career: Dict[str, Any], today: str, tell: Callable) -> None:
    dice = random.Random(f"{rng.world_seed(world)}:booker:{stable_key(player.user_id)}:{today}")
    jobs = {f.id: f for f in open_jobs(db, world.id)}
    career["offers"] = [o for o in career["offers"] if o["until"] >= today and o["fed"] in jobs]
    new = []
    if career["job"]:
        fed = db.get(GameFederationDB, career["job"]["fed"])
        fed.budget = (fed.budget or 0) - career["job"]["wage"]
        career["purse"] += career["job"]["wage"]
        better = [f for f in jobs.values() if (f.prestige or 0) > (fed.prestige or 0) and career["name"] >= (f.prestige or 0) + POACH_AHEAD]
        if better and not career["offers"] and dice.random() < POACH_ODDS and not _grudge(career, better[-1].id, today):
            new.append(better[-1])
    else:
        weeks = _days(career["out_since"] or today, today) // 7
        said_no = []
        for fed_id in career["applied"]:
            fed = jobs.get(fed_id)
            if fed is None:
                continue
            if career["name"] + WAIT * weeks + dice.uniform(-LUCK, LUCK) >= (fed.prestige or 0):
                new.append(fed)
            else:
                said_no.append(fed.name)
        career["applied"] = []
        if said_no:
            tell(f"[JOB] {' and '.join(said_no)} went another way.", player_ids=[player.id])
    for fed in new:
        career["offers"] = [o for o in career["offers"] if o["fed"] != fed.id] + [{"fed": fed.id, "wage": wage(fed), "until": _after(today, OFFER_DAYS)}]
        tell(f"[JOB] {fed.name} wants you as its booker. The offer stands until {_after(today, OFFER_DAYS)}.", player_ids=[player.id])


# -- the page ---------------------------------------------------------------------------

def _mood(confidence: int) -> str:
    return ("delighted with you" if confidence >= 80 else "happy with you" if confidence >= 55 else "watching you" if confidence >= WARNED_BELOW else "losing patience")


def view(db: Session, world: WorldDB, user_id: str) -> Dict[str, Any]:
    career, today = _load(db, world.id).get(user_id), str(world.current_game_date)
    if not career:
        return {"career": None}
    jobs = open_jobs(db, world.id)
    names = {f.id: f for f in jobs}
    job = career["job"]
    fed = db.get(GameFederationDB, job["fed"]) if job else None
    out: Dict[str, Any] = {
        "name": career["name"], "purse": career["purse"], "past": career["past"][:8], "job": None, "openings": [], "most": APPLY,
        "offers": [{"federation_id": o["fed"], "promotion": names[o["fed"]].name, "prestige": names[o["fed"]].prestige or 0, "wage": o["wage"], "until": o["until"]}
                   for o in career["offers"] if o["fed"] in names and o["until"] >= today]}
    if job and fed is not None:
        out["job"] = {"federation_id": fed.id, "promotion": fed.name, "since": job["since"], "wage": job["wage"], "confidence": job["confidence"], "owner": _mood(job["confidence"])}
    else:
        out["openings"] = [{"federation_id": f.id, "promotion": f.name, "prestige": f.prestige or 0, "wage": wage(f), "applied": f.id in career["applied"],
                            "barred": _grudge(career, f.id, today)} for f in jobs]
    return {"career": out}
