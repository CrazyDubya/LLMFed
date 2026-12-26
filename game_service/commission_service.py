"""Athletic commissions: each region has its own rules, and breaking them costs you.

The rules are fixed by region, so a promoter can learn them. The first time a promotion breaks
the rules in a region it gets a warning. After that each rule a show breaks is a fine and a strike
against its licence there. Three strikes in a year and the licence is gone for 60 days: no new
shows can be booked in that region, though the ones already on the calendar still go ahead and a
pay-per-view is never stopped. After 30 days it can be bought back.

Only promotions a player runs are inspected. A computer-run promotion's booker can't see these
rules, so it isn't punished for them. State is one note per world.
"""
from __future__ import annotations

from datetime import date, timedelta
from types import SimpleNamespace
from typing import Any, Dict, Iterable, List, Optional, Set

from sqlalchemy.orm import Session

from game_service import business_office, crowd_memory_service, world_notes
from models.game_models import GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB

KEY = "commissions"
DOCTOR_COST, FINE = 1_500, 5_000
STRIKES, STRIKE_DAYS = 3, 365
BANNED_DAYS, BUY_BACK_AFTER, BUY_BACK = 60, 30, 20_000
MOST_MATCHES, REST_DAYS = 7, 2
RULES = {
    "doctor": f"A doctor has to be at ringside (${DOCTOR_COST:,}).",
    "hardcore": "No hardcore matches: no cage, tables, ladder, street fight, No DQ, I Quit or Last Man Standing.",
    "rest": f"Nobody wrestles within {REST_DAYS} days of their last match.",
    "limit": f"No more than {MOST_MATCHES} matches on a show.",
}
BY_REGION = {
    "Northeast": ("doctor", "hardcore"), "Southeast": (), "Midwest": ("rest",), "Southwest": ("limit",),
    "West Coast": ("doctor", "rest"), "International": ("limit", "hardcore"),
}


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day[:10]) + timedelta(days=days)).isoformat()


def _note(db: Session, world_id: str) -> Dict[str, Any]:
    """``doctors``: shows with one hired. ``files``: promotion, then region: {warned, strikes: [day], banned_on}."""
    return {"doctors": [], "files": {}, **world_notes.load(db, world_id, KEY)}


def _file(note: Dict[str, Any], fed_id: str, region: str) -> Dict[str, Any]:
    return {"warned": False, "strikes": [], "banned_on": None, **note["files"].get(fed_id, {}).get(region, {})}


def _put(note: Dict[str, Any], fed_id: str, region: str, entry: Dict[str, Any]) -> None:
    note["files"] = {**note["files"], fed_id: {**note["files"].get(fed_id, {}), region: entry}}


def _banned_until(entry: Dict[str, Any], today: str) -> Optional[str]:
    if not entry["banned_on"]:
        return None
    until = _after(entry["banned_on"], BANNED_DAYS)
    return until if today < until else None


def _matches(db: Session, show_id: str) -> List[MatchDB]:
    return db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id).filter(
        ShowSegmentDB.show_id == show_id).order_by(ShowSegmentDB.position).all()


def _tired(db: Session, show: ShowDB, people: Iterable[str]) -> Set[str]:
    """Which of them wrestle on another show too soon before this one."""
    return {w for (w,) in db.query(MatchParticipantDB.wrestler_id).join(
        ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id).join(ShowDB, ShowDB.id == ShowSegmentDB.show_id).filter(
        MatchParticipantDB.wrestler_id.in_(set(people)), MatchParticipantDB.role == "competitor", ShowDB.id != show.id,
        ShowDB.is_canceled.is_(False), ShowDB.game_date <= show.game_date,
        ShowDB.game_date > _after(show.game_date, -REST_DAYS)).distinct()}


def suit(db: Session, show: ShowDB, entries: List[Dict[str, Any]]) -> List[str]:
    """Change a suggested card so it keeps the rules where the show is, and say what changed.

    A match a wrestler was promised, and the briefcase match, stay as they are: those are the promoter's to weigh up.
    """
    fed = db.get(GameFederationDB, show.federation_id)
    if fed is None or fed.is_npc:
        return []
    region = crowd_memory_service.market_of(show, fed)
    rules, notes = BY_REGION.get(region or "", ()), []
    matches = [e for e in entries if e["kind"] == "match"]

    def kept(entry: Dict[str, Any]) -> bool:
        return bool(entry.get("request_id")) or "briefcase" in (entry.get("stipulation") or "").lower()

    def hardcore(entry: Dict[str, Any]) -> bool:
        return business_office._is_hardcore(SimpleNamespace(match_type=entry["match_type"], stipulation=entry["stipulation"]))

    if "hardcore" in rules:
        rough = [e for e in matches if hardcore(e)]
        for e in (e for e in rough if not kept(e)):
            e.update(stipulation=None, planned_finish="pinfall", match_type={
                2: "singles", 3: "triple_threat", 4: "fatal_four_way"}.get(len(e["participants"]), e["match_type"]))
        if any(not kept(e) for e in rough):
            notes.append(f"No hardcore matches: the {region} doesn't allow them.")
        if any(kept(e) for e in rough):
            notes.append(f"One match here breaks the {region}'s ban on hardcore matches, and that's a fine.")
    drop = []
    if "rest" in rules:
        tired = _tired(db, show, (p["id"] for e in matches for p in e["participants"]))
        drop = [e for e in matches if tired & {p["id"] for p in e["participants"]} and not kept(e) and not e["is_title_match"]]
        if len(matches) - len(drop) < 1:
            drop = []
        elif drop:
            notes.append(f"Left off whoever wrestled in the last {REST_DAYS} days, as the {region} asks.")
    if "limit" in rules:
        left = [e for e in matches if e not in drop]
        spare = [e for e in left[:-1] if not kept(e) and not e["is_title_match"]][:max(0, len(left) - MOST_MATCHES)]
        if spare:
            drop += spare
            notes.append(f"Kept to {MOST_MATCHES} matches, the most the {region} allows.")
    entries[:] = [e for e in entries if not any(e is d for d in drop)]
    if "doctor" in rules and not has_doctor(db, show):
        notes.append(f"Booking this also hires a ringside doctor for ${DOCTOR_COST:,}, as the {region} asks.")
    return notes


def has_doctor(db: Session, show: ShowDB) -> bool:
    return show.id in _note(db, show.world_id)["doctors"]


def hire_if_asked(db: Session, show: ShowDB) -> None:
    """Hire the doctor a suggested card said it would, where the region wants one."""
    fed = db.get(GameFederationDB, show.federation_id)
    if fed is not None and not fed.is_npc and "doctor" in BY_REGION.get(crowd_memory_service.market_of(show, fed) or "", ()) \
            and not has_doctor(db, show):
        hire_doctor(db, show, True)


def licensed_region(db: Session, fed: GameFederationDB, first: str, today: str) -> str:
    """``first`` if the promotion may run there, or the most easygoing region where it may."""
    note = _note(db, fed.world_id)
    order = [first, *sorted(BY_REGION, key=lambda r: (len(BY_REGION[r]), r))]
    return next((r for r in order if not _banned_until(_file(note, fed.id, r), today)), first)


def broken(db: Session, show: ShowDB, region: Optional[str], doctor: bool) -> Dict[str, str]:
    """Which rules this card breaks, each with who or what does it."""
    rules = BY_REGION.get(region or "", ())
    out: Dict[str, str] = {}
    matches = _matches(db, show.id) if rules else []
    if "doctor" in rules and not doctor and matches:
        out["doctor"] = "There's no doctor."
    if "hardcore" in rules:
        kinds = [m.stipulation or m.match_type.replace("_", " ") for m in matches if business_office._is_hardcore(m)]
        if kinds:
            out["hardcore"] = f"On the card: {', '.join(kinds)}."
    if "limit" in rules and len(matches) > MOST_MATCHES:
        out["limit"] = f"This card has {len(matches)}."
    if "rest" in rules and matches:
        here = {w for (w,) in db.query(MatchParticipantDB.wrestler_id).filter(
            MatchParticipantDB.match_id.in_([m.id for m in matches]), MatchParticipantDB.role == "competitor")}
        tired = _tired(db, show, here)
        if tired:
            names = [n for (n,) in db.query(GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(tired)).order_by(GameWrestlerDB.name)]
            out["rest"] = f"Working too soon: {', '.join(names)}."
    return out


def check_booking(db: Session, fed_id: str, region: Optional[str], show_type: str, today: Optional[str]) -> None:
    """Raises if the promotion has lost its licence in the region a new show would be in."""
    fed = db.get(GameFederationDB, fed_id)
    if fed is None or fed.is_npc or show_type == "ppv" or not today:
        return
    where = region or fed.home_region
    until = _banned_until(_file(_note(db, fed.world_id), fed.id, where), today) if where else None
    if until:
        raise ValueError(f"You've lost your licence in the {where} until {until}. Book another region.")


def hire_doctor(db: Session, show: ShowDB, hired: bool) -> None:
    if show.is_completed or show.is_canceled:
        raise ValueError("This show has already run or was called off.")
    note = _note(db, show.world_id)
    note["doctors"] = [s for s in note["doctors"] if s != show.id] + ([show.id] if hired else [])
    world_notes.save(db, show.world_id, KEY, note)


def buy_back(db: Session, world: WorldDB, fed: GameFederationDB, region: str) -> None:
    today, note = str(world.current_game_date), _note(db, world.id)
    entry = _file(note, fed.id, region)
    if not _banned_until(entry, today):
        raise ValueError("You have a licence there.")
    opens = _after(entry["banned_on"], BUY_BACK_AFTER)
    if today < opens:
        raise ValueError(f"The commission won't hear from you until {opens}.")
    if (fed.budget or 0) < BUY_BACK:
        raise ValueError(f"It costs ${BUY_BACK:,} and the budget can't cover it.")
    fed.budget = (fed.budget or 0) - BUY_BACK
    _put(note, fed.id, region, {**entry, "strikes": [], "banned_on": None})
    world_notes.save(db, world.id, KEY, note)


def on_show(db: Session, show: ShowDB, fed: Optional[GameFederationDB], log_event) -> List[str]:
    """The inspector's report, once a player's show is over."""
    if fed is None or fed.is_npc:
        return []
    region = crowd_memory_service.market_of(show, fed)
    note = _note(db, show.world_id)
    doctor = show.id in note["doctors"]
    if doctor:
        note["doctors"] = [s for s in note["doctors"] if s != show.id]
        fed.budget = (fed.budget or 0) - DOCTOR_COST
    faults = broken(db, show, region, doctor)
    lines: List[str] = []
    if faults and region:
        today, entry = str(show.game_date), _file(note, fed.id, region)
        what = " ".join(faults.values())
        if not entry["warned"]:
            entry["warned"] = True
            lines.append(f"The {region} commission has warned {fed.name} about {show.name}. {what} Next time it's a fine.")
        else:
            fine = FINE * len(faults)
            fed.budget = (fed.budget or 0) - fine
            entry["strikes"] = [d for d in entry["strikes"] if d > _after(today, -STRIKE_DAYS)] + [today] * len(faults)
            lines.append(f"The {region} commission fined {fed.name} ${fine:,} for {show.name}. {what}")
            if len(entry["strikes"]) >= STRIKES and not _banned_until(entry, today):
                entry.update(strikes=[], banned_on=today)
                lines.append(f"{fed.name} has lost its licence in the {region} until {_after(today, BANNED_DAYS)}.")
        _put(note, fed.id, region, entry)
        log_event("commission", " ".join(lines), [fed.id], 6)
    if doctor or faults:
        world_notes.save(db, show.world_id, KEY, note)
    return lines


def view(db: Session, world: WorldDB, show: ShowDB, fed: GameFederationDB) -> Dict[str, Any]:
    """This show's region, its rules, which of them the card breaks as booked, and how you stand there."""
    today, note = str(world.current_game_date), _note(db, world.id)
    region = crowd_memory_service.market_of(show, fed)
    doctor, entry = show.id in note["doctors"], _file(note, fed.id, region or "")
    faults = broken(db, show, region, doctor)
    strikes = [d for d in entry["strikes"] if d > _after(today, -STRIKE_DAYS)]
    until = _banned_until(entry, today)
    return {"region": region, "rules": [{"key": k, "text": RULES[k], "broken": faults.get(k)} for k in BY_REGION.get(region or "", ())],
            "doctor": doctor, "doctor_cost": DOCTOR_COST, "wants_doctor": "doctor" in BY_REGION.get(region or "", ()),
            "warned": entry["warned"], "strikes": len(strikes), "strikes_most": STRIKES, "fine": FINE, "banned_until": until,
            "buy_back": {"cost": BUY_BACK, "from": _after(entry["banned_on"], BUY_BACK_AFTER)} if until else None}
