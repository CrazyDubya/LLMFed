"""Long runs as things people start, watch, steer and come back from.

A run belongs to the world it started from. Everyone who plays there can read
its history. The host starts and stops it. Each owner sees their own house's
choices, writes their own will and note, and nobody else ever sees either
before its time (the note, never).
"""

from __future__ import annotations

import threading
from dataclasses import asdict
from typing import Any, Dict, List, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from game_service.eras import bridge, engine, laws, legends, lives, succession, wishes, work
from game_service.eras.state import State, from_dict, say_year, to_dict
from models.core_models import PlayerDB, UserDB, WorldDB
from models.era_models import EraMomentDB, EraPageDB, EraRunDB

READY, RUNNING, STOPPED, STUCK, FAILED = "ready", "running", "stopped", "stuck", "failed"
LONGEST = 1_000_000
MAX_RUNS = 12
MAX_MOMENTS = 12
PAGE = 40
_guard = threading.Lock()
_asked_to_stop: set = set()


class EraError(ValueError):
    """Something a run can't do, in plain words."""


# -- starting and steering ---------------------------------------------------

def create(db: Session, world: WorldDB, user_id: str, years: int, name: Optional[str] = None, stop_on: Optional[List[str]] = None) -> EraRunDB:
    """Copy the world as it stands into the start of a run. Nothing is played yet."""
    if db.query(EraRunDB).filter(EraRunDB.from_world_id == world.id).count() >= MAX_RUNS:
        raise EraError(f"A world can have {MAX_RUNS} long runs. Remove one first.")
    state = bridge.from_world(db, world)
    if len(state.houses) < 2:
        raise EraError("A long run needs at least two promotions.")
    players = {p.federation_id: p.user_id for p in db.query(PlayerDB).filter(PlayerDB.world_id == world.id, PlayerDB.is_active)
               if p.federation_id}
    seats = {str(h.id): players[h.ref] for h in state.houses if h.ref in players}
    run = EraRunDB(from_world_id=world.id, name=(name or f"{world.name}: the long run").strip()[:100], created_by=user_id, seats=seats,
                   began=state.year, year=state.year, until=state.year + _years(years), stop_on=_stops(stop_on), loose=[], status=READY)
    db.add(run)
    db.flush()
    db.add(EraMomentDB(run_id=run.id, year=state.year, label="Where it began", state=to_dict(state)))
    db.add(EraMomentDB(run_id=run.id, year=state.year, label="Now", is_now=1, state=to_dict(state)))
    db.flush()
    return run


def _years(years: int) -> int:
    if not 1 <= years <= LONGEST:
        raise EraError(f"A run is 1 to {LONGEST:,} seasons at a time.")
    return years


def _stops(stop_on: Optional[List[str]]) -> List[str]:
    wrong = [s for s in stop_on or [] if s not in work.STOPS]
    if wrong:
        raise EraError(f"It can't stop for {wrong[0]}.")
    return sorted(set(stop_on or []))


def start(db: Session, run: EraRunDB, years: Optional[int] = None, stop_on: Optional[List[str]] = None) -> None:
    """Mark the run as running, further on if ``years`` says so. The route plays it."""
    if run.status == RUNNING:
        raise EraError("It's already running.")
    if years is not None:
        run.until = run.year + _years(years)
    elif run.year >= run.until:
        raise EraError("Say how many more seasons to play.")
    if stop_on is not None:
        run.stop_on = _stops(stop_on)
    run.status, run.note = RUNNING, None
    with _guard:
        _asked_to_stop.discard(run.id)
    db.flush()


def ask_to_stop(run: EraRunDB) -> None:
    with _guard:
        _asked_to_stop.add(run.id)


def wants_to_stop(run_id: str) -> bool:
    with _guard:
        return run_id in _asked_to_stop


def now(db: Session, run: EraRunDB) -> EraMomentDB:
    return db.query(EraMomentDB).filter(EraMomentDB.run_id == run.id, EraMomentDB.is_now == 1).one()


def job(db: Session, run: EraRunDB) -> Dict[str, Any]:
    """What the next stretch needs, as plain data for another process."""
    mine = [int(k) for k in run.seats]
    return {"raw": now(db, run).state, "end": run.until, "loose": run.loose,
            "stops": {k: mine for k in run.stop_on}}


def absorb(db: Session, run: EraRunDB, done: Dict[str, Any]) -> bool:
    """Write down what a stretch played. Returns whether there's more to do."""
    if done["undo"] is not None:
        db.query(EraPageDB).filter(EraPageDB.run_id == run.id, EraPageDB.to_year >= done["undo"], EraPageDB.kind != "undo").delete(
            synchronize_session=False)
    for page in done["pages"]:
        db.add(EraPageDB(run_id=run.id, kind=page["kind"], year=page.get("from", page["year"]), to_year=page.get("to", page["year"]), data=page))
    moment = now(db, run)
    moment.state, moment.year = done["state"], done["state"]["year"]
    run.year, run.loose = done["state"]["year"], done["loose"]
    if done["stuck"]:
        s = done["stuck"]
        run.status = STUCK
        run.note = f"{s['problem']} It happened {s['tries']} times within a generation, last in {say_year(s['year'])}, and the world couldn't mend itself."
    elif done["stopped"]:
        run.status, run.note = STOPPED, done["stopped"][:300]
    elif run.year >= run.until:
        run.status, run.note = READY, None
    elif wants_to_stop(run.id):
        run.status, run.note = STOPPED, "Stopped early."
    if run.status == RUNNING:
        db.flush()
        return True
    _thin(db, run)
    _bookmark(db, run, moment)
    db.flush()
    return False


def _bookmark(db: Session, run: EraRunDB, moment: EraMomentDB) -> None:
    """Keep this place, so someone can come back to it after the run has moved on."""
    if db.query(EraMomentDB).filter(EraMomentDB.run_id == run.id, EraMomentDB.is_now == 0, EraMomentDB.year == run.year).count():
        return
    db.add(EraMomentDB(run_id=run.id, year=run.year, label=f"{moment.state['era']['name']}", state=moment.state))
    db.flush()
    kept = db.query(EraMomentDB).filter(EraMomentDB.run_id == run.id, EraMomentDB.is_now == 0).order_by(EraMomentDB.year).all()
    for extra in kept[1:-1][:max(0, len(kept) - MAX_MOMENTS)]:
        db.delete(extra)  # the beginning and the newest always stay


def _thin(db: Session, run: EraRunDB) -> None:
    """A run that went further remembers its old seasons less closely: bind them into generations."""
    edge = (run.year - work.SEASONS) // engine.GENERATION * engine.GENERATION
    rows = db.query(EraPageDB).filter(EraPageDB.run_id == run.id, EraPageDB.kind == "season", EraPageDB.year <= edge).order_by(EraPageDB.year).all()
    groups: Dict[int, List[EraPageDB]] = {}
    for row in rows:
        groups.setdefault((row.year - 1) // engine.GENERATION, []).append(row)
    for group in groups.values():
        if group[-1].year >= run.year - work.GENERATIONS:
            page = work.condense([r.data for r in group])
            db.add(EraPageDB(run_id=run.id, kind="generation", year=page["year"], to_year=page["to"], data=page))
        for row in group:
            db.delete(row)
    db.query(EraPageDB).filter(EraPageDB.run_id == run.id, EraPageDB.kind == "generation",
                               EraPageDB.to_year < run.year - work.GENERATIONS).delete(synchronize_session=False)


def fail(db: Session, run: EraRunDB) -> None:
    run.status = FAILED
    run.note = "Something went wrong. Everything up to here is kept, and it can carry on."


def remove(db: Session, run: EraRunDB) -> None:
    if run.status == RUNNING:
        raise EraError("Stop it first.")
    for table in (EraPageDB, EraMomentDB):
        db.query(table).filter(table.run_id == run.id).delete(synchronize_session=False)
    db.delete(run)


# -- the estate --------------------------------------------------------------

def _mine(run: EraRunDB, state: State, user_id: str) -> Any:
    house = next((state.house(int(k)) for k, v in run.seats.items() if v == user_id), None)
    if house is None:
        raise EraError("You don't have a franchise in this run.")
    return house


def write_estate(db: Session, run: EraRunDB, user_id: str, will: Optional[Dict[str, Any]], note: Optional[Dict[str, Any]]) -> None:
    """A player's own will and private note. Leaving one out takes it back, and they'd write it for you."""
    if run.status == RUNNING:
        raise EraError("Stop the run before you change your will.")
    moment = now(db, run)
    state = from_dict(moment.state)
    house = _mine(run, state, user_id)
    heirs = [h["name"] for h in house.heirs]
    try:
        house.will = succession.clean_will(will, heirs, house.owner.name, state.year) if will else None
        if note and str(note.get("text") or "").strip():
            if house.will is None:
                raise EraError("Pick who gets the book first. The note is for them.")
            house.note = succession.clean_note(note, house.will["heir"], house.owner.name, state.year)
        else:
            house.note = None
    except ValueError as e:
        raise EraError(str(e)) from e
    moment.state = to_dict(state)
    db.flush()


def bring_life(db: Session, run: EraRunDB, user_id: str, heir: str, sheet: Dict[str, Any]) -> None:
    """Give one of your heirs a life written somewhere else."""
    if run.status == RUNNING:
        raise EraError("Stop the run before you change an heir.")
    moment = now(db, run)
    state = from_dict(moment.state)
    house = _mine(run, state, user_id)
    at = next((i for i, h in enumerate(house.heirs) if h["name"] == heir), None)
    if at is None:
        raise EraError("You have no heir by that name.")
    try:
        life = lives.from_sheet(sheet, state.year)
    except ValueError as e:
        raise EraError(str(e)) from e
    if life["name"] != heir and any(h["name"] == life["name"] for h in house.heirs):
        raise EraError("You already have an heir by that name.")
    house.heirs[at] = life
    if house.will is not None and heir in (house.will["heir"], *house.will["shares"], *house.will["cut"]):
        house.will = house.note = None  # it named someone who isn't there any more
    moment.state = to_dict(state)
    db.flush()


# -- reading -----------------------------------------------------------------

def brief(db: Session, run: EraRunDB) -> Dict[str, Any]:
    return {
        "id": run.id, "name": run.name, "status": run.status, "note": run.note, "began": run.began, "year": run.year, "until": run.until,
        "stop_on": run.stop_on, "stopping": wants_to_stop(run.id) and run.status == RUNNING,
    }


def view(db: Session, run: EraRunDB, user_id: str) -> Dict[str, Any]:
    """Where the run stands: the houses as anyone sees them, your own in full, the laws, the records and the legends."""
    state = from_dict(now(db, run).state)
    seats = {int(k): v for k, v in run.seats.items()}
    users = {u.id: u.display_name or u.username for u in db.query(UserDB).filter(UserDB.id.in_(set(seats.values())))}
    people = {p.id: p for p in state.people}
    rows = []
    for h in sorted(state.houses, key=lambda h: (h.fallen > 0, -h.fans, h.id)):
        mine = seats.get(h.id) == user_id
        rows.append({
            "id": h.id, "name": h.name, "short": h.short, "style": h.style, "founded": h.founded, "generation": h.generation,
            "owner": h.owner.name, "since": h.owner.since, "prestige": round(h.prestige), "fans": round(h.fans, 1), "customs": h.customs,
            "event": h.event, "fallen": h.fallen or None, "regent": h.regent["name"] if h.regent else None, "hall": h.hall,
            "seat": users.get(seats.get(h.id)), "mine": mine,
            "titles": [{"name": t.name, "holder": people[t.holder].name if t.holder in people else None, "lineage": t.lineage}
                       for t in state.titles if t.house == h.id],
        })
    era = state.era
    return {
        **brief(db, run), "houses": rows, "mine": _own(state, seats, user_id),
        "era": {"name": era.name, "began": era.began, "laws": [law_view(law) for law in reversed(era.laws)],
                "rules": [{"key": k, "means": r[3], "value": era.rules[k], "low": r[0], "high": r[1], "first": r[2]} for k, r in laws.RULES.items()]},
        "records": state.records, "books": [{"name": k, **v} for k, v in state.kinds.items()], "totals": state.totals,
        "banned": len(state.banned), "wishes": [w | {"request": wishes.request(w, run.name)} for w in reversed(state.wishes)],
        "legends": [{"id": r["id"], "name": r["name"], "year": r["year"], "tale": legends.tell(r, state.year), "true": r["true"]}
                    for r in sorted(state.legends, key=lambda r: (-r["worth"], r["id"]))[:24]],
        "moments": [{"id": m.id, "year": m.year, "label": m.label, "now": bool(m.is_now)} for m in db.query(
            EraMomentDB.id, EraMomentDB.year, EraMomentDB.label, EraMomentDB.is_now).filter(EraMomentDB.run_id == run.id).order_by(
                EraMomentDB.year, EraMomentDB.is_now)],
        "pages": dict(db.query(EraPageDB.kind, func.count(EraPageDB.id)).filter(EraPageDB.run_id == run.id).group_by(EraPageDB.kind).all()),
    }


def law_view(law: Dict[str, Any]) -> Dict[str, Any]:
    return {k: law.get(k) for k in ("name", "year", "by", "why", "share", "changes", "kind", "times")}


def _own(state: State, seats: Dict[int, str], user_id: str) -> Optional[Dict[str, Any]]:
    house = next((state.house(k) for k, v in seats.items() if v == user_id), None)
    if house is None:
        return None
    heirs = []
    for h in house.heirs:
        known = {k: h[k] for k in ("name", "born", "relation")} | {"age": state.year - h["born"]}
        if h["relation"] == "niece or nephew" and h.get("gender") in ("female", "male"):
            known["relation"] = "niece" if h["gender"] == "female" else "nephew"
        if h.get("events") is not None:
            known["life"] = {k: h.get(k) for k in ("events", "people", "memories", "traits", "close")}
        heirs.append(known)
    return {
        "id": house.id, "name": house.name, "cash": round(house.cash), "guidance": house.guidance, "will": house.will, "note": house.note,
        "read": house.read, "terms": house.bound, "heirs": heirs, "owner": {**asdict(house.owner), "age": state.year - house.owner.born},
        "titles": [{"id": t.id, "name": t.name} for t in state.titles if t.house == house.id],
        "enemies": [{"id": o.id, "name": o.name, "feeling": round(house.relations.get(o.id, 0))} for o in state.houses if o.id != house.id],
    }


def pages(db: Session, run: EraRunDB, user_id: str, kind: str, before: Optional[int] = None, limit: int = PAGE) -> List[Dict[str, Any]]:
    """Pages of history, newest first, with only your own house's choices and secrets in them."""
    query = db.query(EraPageDB).filter(EraPageDB.run_id == run.id)
    query = query.filter(EraPageDB.kind.in_(("undo", "mended"))) if kind == "trouble" else query.filter(EraPageDB.kind == kind)
    if before is not None:
        query = query.filter(EraPageDB.year < before)
    mine = {int(k) for k, v in run.seats.items() if v == user_id}
    return [for_reader(row.data, mine) for row in query.order_by(EraPageDB.year.desc(), EraPageDB.id.desc()).limit(min(limit, 100))]


def for_reader(page: Dict[str, Any], mine: set) -> Dict[str, Any]:
    out = dict(page)
    if "decisions" in page:
        out["decisions"] = [d for d in page["decisions"] if d["house"] in mine]
    if "standings" in page:
        out["standings"] = [h if h["id"] in mine else {k: v for k, v in h.items() if k not in ("cash", "plan")} for h in page["standings"]]
    if "handovers" in page:
        out["handovers"] = [h if h["house"] in mine else {k: v for k, v in h.items() if k != "private"} for h in page["handovers"]]
    if "change" in page:
        out["change"] = law_view(page["change"]) | {"act": page["change"]["act"]}
    return out
