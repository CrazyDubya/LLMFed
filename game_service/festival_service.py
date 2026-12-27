"""Festival week: once a year every promotion runs its shows in one region and fights over the same crowd.

It's the week of the first Monday in May, in a different region each year, settled by the world's
seed. Fans travel for it, so a show there draws better than usual and the region doesn't
tire of wrestling that week. But they are the same fans: the promotions in town split them by
prestige, and a booth, with up to three wrestlers signing autographs, pulls more of them in.

Computer-run promotions move that week's television there and take a booth when they can afford
it. A player's shows go where the player sends them. Pay-per-views stay at home. When the week is
over the best-rated show in town is named show of the festival.
"""
from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import rng, world_notes
from game_service.world_service import REGIONS, calculate_venue_cost, pick_venue
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, ShowDB, WorldDB
from models.ids import stable_key

KEY = "festival"
MONTH, DAYS = 5, 7
NOTICE_DAYS = 28
BOOTH_COST, BOOTH_PULL, BOOTH_SEATS, BOOTH_POP = 10_000, 25, 3, 2
AI_BOOTH_MONEY = 400_000
GOOD_YEAR, PER_SHARE = 0.10, 0.5     # a festival crowd, and what a bigger share of it is worth
WORST, BEST = -0.05, 0.25
PRESTIGE, MOMENTUM = 2, 8            # for the show of the festival
KEPT = 20


def week(world: WorldDB, year: int) -> Dict[str, str]:
    """That year's festival: where it is and its Monday and Sunday."""
    first = date(year, MONTH, 1)
    monday = first + timedelta(days=(7 - first.weekday()) % 7)
    region = random.Random(f"{rng.world_seed(world) or stable_key(world.id)}:festival:{year}").choice(REGIONS)
    return {"region": region, "from": monday.isoformat(), "to": (monday + timedelta(days=DAYS - 1)).isoformat()}


def _on(world: Optional[WorldDB], day: Optional[str]) -> Optional[Dict[str, str]]:
    """The festival, if this day is in it."""
    if world is None or not day or day[5:7] != f"{MONTH:02d}":
        return None
    here = week(world, int(day[:4]))
    return here if here["from"] <= day[:10] <= here["to"] else None


def in_town(db: Session, show: ShowDB) -> Optional[Dict[str, str]]:
    """The festival this show is part of, if it is."""
    if db is None or not getattr(show, "world_id", None) or getattr(show, "show_type", None) == "ppv":
        return None
    here = _on(db.get(WorldDB, show.world_id), show.game_date)
    return here if here and show.region == here["region"] else None


def _note(db: Session, world_id: str) -> Dict[str, Any]:
    return {"booths": {}, "past": [], **world_notes.load(db, world_id, KEY)}


def _booths(db: Session, world_id: str, year: str) -> Dict[str, List[str]]:
    note = _note(db, world_id)
    return note["booths"] if note.get("year") == year else {}


def _pulls(db: Session, world_id: str, here: Dict[str, str]) -> Dict[str, float]:
    """How hard each promotion with a show in town pulls the crowd."""
    rows = db.query(GameFederationDB.id, GameFederationDB.prestige).join(ShowDB, ShowDB.federation_id == GameFederationDB.id).filter(
        ShowDB.world_id == world_id, ShowDB.region == here["region"], ShowDB.show_type != "ppv", ShowDB.is_canceled.is_(False),
        ShowDB.game_date >= here["from"], ShowDB.game_date <= here["to"]).distinct().all()
    booths = _booths(db, world_id, here["from"][:4])
    return {fid: max(5.0, float(prestige or 0)) + (BOOTH_PULL if booths.get(fid) else 0) for fid, prestige in rows}


def fill_change(db: Session, show: ShowDB) -> Optional[float]:
    """What the festival does to this show's crowd, or None if it isn't part of one."""
    here = in_town(db, show)
    if here is None:
        return None
    pulls = _pulls(db, show.world_id, here)
    if show.federation_id not in pulls:
        return GOOD_YEAR
    share = pulls[show.federation_id] / sum(pulls.values())
    return round(max(WORST, min(BEST, GOOD_YEAR + PER_SHARE * (share - 1 / len(pulls)))), 4)


def move_here(db: Session, world: WorldDB, show: ShowDB) -> None:
    """Take a show to the festival: its region, a building there and what that costs."""
    here = _on(world, show.game_date)
    if here is None:
        raise ValueError("That show isn't in festival week.")
    if show.is_completed or show.is_canceled or show.live_state:
        raise ValueError("That show can't move any more.")
    if show.show_type == "ppv":
        raise ValueError("Pay-per-views stay at home.")
    if show.region == here["region"]:
        return
    capacity = show.capacity or 5000
    show.region, show.venue_cost = here["region"], calculate_venue_cost(here["region"], capacity)
    with rng.seeded(rng.world_seed(world), f"festival:venue:{stable_key(show.id)}", world.id):
        show.venue = pick_venue(here["region"], capacity, world)
    db.flush()


def take_booth(db: Session, world: WorldDB, fed: GameFederationDB, wrestler_ids: List[str]) -> None:
    today = str(world.current_game_date)
    here = week(world, int(today[:4]))
    if not _soon(here, today):
        raise ValueError("Booths go on sale four weeks before the festival.")
    if today > here["from"]:
        raise ValueError("The doors are open. It's too late for a booth.")
    if not 1 <= len(wrestler_ids) <= BOOTH_SEATS or len(set(wrestler_ids)) != len(wrestler_ids):
        raise ValueError(f"Send one to {BOOTH_SEATS} wrestlers.")
    signed = db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed.id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True),
        GameWrestlerDB.id.in_(wrestler_ids)).all()
    if len({w.id for w in signed}) != len(wrestler_ids):
        raise ValueError("They have to be signed to you.")
    note = _note(db, world.id)
    booths = note["booths"] if note.get("year") == today[:4] else {}
    if fed.id in booths:
        raise ValueError("You have a booth already.")
    if (fed.budget or 0) < BOOTH_COST:
        raise ValueError(f"A booth costs ${BOOTH_COST:,} and the budget can't cover it.")
    fed.budget = (fed.budget or 0) - BOOTH_COST
    for w in {w.id: w for w in signed}.values():
        w.popularity = min(100, (w.popularity or 0) + BOOTH_POP)
    world_notes.save(db, world.id, KEY, {**note, "year": today[:4], "booths": {**booths, fed.id: list(wrestler_ids)}})


def _soon(here: Dict[str, str], today: str) -> bool:
    opens = (date.fromisoformat(here["from"]) - timedelta(days=NOTICE_DAYS)).isoformat()
    return opens <= today <= here["to"]


def daily(db: Session, world: WorldDB, today: str, log_event: Callable, tell: Callable) -> List[str]:
    """Announce it, send the computer-run promotions there, and name the best show when it's over. Runs before the day's shows."""
    if today[5:7] not in (f"{MONTH - 1:02d}", f"{MONTH:02d}"):
        return []
    here = week(world, int(today[:4]))
    start = date.fromisoformat(here["from"])
    lines: List[str] = []
    if today == (start - timedelta(days=NOTICE_DAYS)).isoformat():
        lines.append(f"Festival week is in the {here['region']} this year, from {here['from']}.")
        log_event("festival", lines[0], [], 5)
        feds = db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True))
        tell(f"[FESTIVAL] Take your shows to the {here['region']} for the week of {here['from']}, and a booth if you want a bigger share of the crowd.",
             federation_ids=[f.id for f in feds if not f.is_npc])
    if today == here["from"]:
        _ai_booths(db, world)
    if here["from"] <= today <= (start + timedelta(days=DAYS)).isoformat():
        yesterday = (date.fromisoformat(today) - timedelta(days=1)).isoformat()
        for show in db.query(ShowDB).join(GameFederationDB, GameFederationDB.id == ShowDB.federation_id).filter(
                ShowDB.world_id == world.id, GameFederationDB.is_npc.is_(True), ShowDB.game_date.in_((yesterday, today)),
                ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False), ShowDB.show_type != "ppv").order_by(ShowDB.id).all():
            if _on(world, show.game_date) and not show.live_state:
                move_here(db, world, show)
    if today == (start + timedelta(days=DAYS + 1)).isoformat():  # Sunday's shows can run on Monday
        lines += _best(db, world, here, log_event)
    return lines


def _ai_booths(db: Session, world: WorldDB) -> None:
    for fed in db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id, GameFederationDB.is_npc.is_(True),
                                                 GameFederationDB.is_active.is_(True), GameFederationDB.budget >= AI_BOOTH_MONEY).order_by(GameFederationDB.id).all():
        stars = db.query(GameWrestlerDB.id).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
            ContractDB.federation_id == fed.id, ContractDB.status == "active", GameWrestlerDB.is_active.is_(True)).order_by(
            GameWrestlerDB.popularity.desc(), GameWrestlerDB.id).limit(BOOTH_SEATS).all()
        if stars:
            take_booth(db, world, fed, [w for (w,) in stars])


def _shows(db: Session, world_id: str, here: Dict[str, str]):
    return db.query(ShowDB, GameFederationDB).join(GameFederationDB, GameFederationDB.id == ShowDB.federation_id).filter(
        ShowDB.world_id == world_id, ShowDB.region == here["region"], ShowDB.show_type != "ppv", ShowDB.is_canceled.is_(False),
        ShowDB.game_date >= here["from"], ShowDB.game_date <= here["to"]).order_by(ShowDB.game_date, ShowDB.id)


def _best(db: Session, world: WorldDB, here: Dict[str, str], log_event: Callable) -> List[str]:
    ran = [(s, f) for s, f in _shows(db, world.id, here) if s.is_completed and s.overall_rating is not None]
    note = _note(db, world.id)
    year = here["from"][:4]
    if not ran or any(p["year"] == year for p in note["past"]):
        return []
    show, fed = max(ran, key=lambda r: (r[0].overall_rating, r[0].attendance or 0, stable_key(r[0].id)))
    fed.prestige = min(100, (fed.prestige or 0) + PRESTIGE)
    fed.momentum = min(100, (50 if fed.momentum is None else fed.momentum) + MOMENTUM)
    past = {"year": year, "region": here["region"], "show_id": show.id, "show": show.name, "promotion": fed.name,
            "rating": show.overall_rating, "crowd": sum(s.attendance or 0 for s, _f in ran)}
    world_notes.save(db, world.id, KEY, {**note, "past": [past, *note["past"]][:KEPT]})
    line = f"{show.name} by {fed.name} is the show of the festival, at {show.overall_rating:.1f} stars. {past['crowd']:,} fans came to the week."
    log_event("festival", line, [fed.id], 6)
    return [line]


def view(db: Session, world: WorldDB, fed: Optional[GameFederationDB]) -> Dict[str, Any]:
    """The week, who's in town, and what this promoter can still do about it."""
    today = str(world.current_game_date)
    here = week(world, int(today[:4]))
    if today > here["to"]:
        here = week(world, int(today[:4]) + 1)
    note, booths = _note(db, world.id), _booths(db, world.id, here["from"][:4])
    town: Dict[str, Dict[str, Any]] = {}
    for show, who in _shows(db, world.id, here):
        row = town.setdefault(who.id, {"promotion": who.name, "yours": bool(fed and who.id == fed.id), "booth": bool(booths.get(who.id)), "shows": 0, "fans": 0, "best": None})
        row["shows"] += 1
        row["fans"] += show.attendance or 0
        if show.overall_rating is not None:
            row["best"] = max(row["best"] or 0, show.overall_rating)
    pulls = _pulls(db, world.id, here)
    for fid, row in town.items():
        row["share"] = round(100 * pulls[fid] / sum(pulls.values()))
    out: Dict[str, Any] = {**here, "soon": _soon(here, today), "on": here["from"] <= today <= here["to"], "past": note["past"][:5],
                           "town": sorted(town.values(), key=lambda r: (-r["share"], r["promotion"]))}
    if fed is not None:
        mine = db.query(ShowDB).filter(ShowDB.federation_id == fed.id, ShowDB.is_canceled.is_(False), ShowDB.show_type != "ppv",
                                       ShowDB.game_date >= here["from"], ShowDB.game_date <= here["to"]).order_by(ShowDB.game_date, ShowDB.id)
        out["shows"] = [{"id": s.id, "name": s.name, "date": s.game_date, "there": s.region == here["region"],
                         "can_move": not s.is_completed and not s.live_state and s.region != here["region"]} for s in mine]
        out["booth"] = {"cost": BOOTH_COST, "seats": BOOTH_SEATS, "taken": fed.id in booths, "open": out["soon"] and today <= here["from"]}
    return out
