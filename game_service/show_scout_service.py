"""Scout a rival's show: put one of your own people in the crowd and hear what they saw.

Pick a rival's show in the next two weeks and someone of yours who isn't
working that night. When the show is over they report:

* what shape the roster is in: tired legs, and who is on the shelf;
* who is unhappy, and whose deal is running down;
* the match the building talked about on the way out.

How much they pick up goes by their ring psychology. How likely they are to
be recognised goes by their popularity, so a nobody with a good brain is the
one to send. Someone who is spotted brings half a report home and the rival
hears about it. Rolls come from the world's seed.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import rng, world_notes
from models.game_models import (
    ContractDB, GameFederationDB, GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB,
    WrestlerStatsDB,
)
from models.ids import stable_key

KEY = "show_scouts"
COST = 1_000
AHEAD_DAYS = 14
KEPT = 6
TIRED, UNHAPPY, DEAL_DAYS = 50, 40, 120
SPOTTED_REGARD = -5


class ScoutTripError(ValueError):
    """Can't be done; the text says why."""


def _trips(db: Session, world_id: str) -> Dict[str, List[dict]]:
    return {fed: list(rows) for fed, rows in world_notes.load(db, world_id, KEY).items()}


def _out(trips: Dict[str, List[dict]], federation_id: str) -> Optional[dict]:
    return next((t for t in trips.get(federation_id, []) if t["status"] == "out"), None)


def _spot_chance(w: GameWrestlerDB) -> int:
    return 5 + (w.popularity or 0) // 2


def _ear(stats: Optional[WrestlerStatsDB]) -> int:
    """The chance, 0-100, of picking up any one thing."""
    return 35 + (50 if stats is None or stats.psychology is None else stats.psychology) // 2


def _shows(db: Session, world: WorldDB, federation_id: str) -> List[ShowDB]:
    today = world.current_game_date
    until = (date.fromisoformat(today) + timedelta(days=AHEAD_DAYS)).isoformat()
    return db.query(ShowDB).filter(
        ShowDB.world_id == world.id, ShowDB.federation_id != federation_id, ShowDB.is_completed.is_(False),
        ShowDB.is_canceled.is_(False), ShowDB.game_date > today, ShowDB.game_date <= until,
    ).order_by(ShowDB.game_date, ShowDB.id).limit(12).all()


def _working(db: Session, world_id: str, day: str) -> set:
    return {w for (w,) in db.query(MatchParticipantDB.wrestler_id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchParticipantDB.match_id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(ShowDB.world_id == world_id, ShowDB.game_date == day)}


def _people(db: Session, federation_id: str) -> List[tuple]:
    return (db.query(GameWrestlerDB, WrestlerStatsDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id)
            .outerjoin(WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id)
            .filter(ContractDB.federation_id == federation_id, ContractDB.status == "active",
                    GameWrestlerDB.is_active.is_(True), GameWrestlerDB.is_injured.is_(False))
            .order_by(GameWrestlerDB.popularity, GameWrestlerDB.id).all())


def view(db: Session, world: WorldDB, federation_id: str) -> Dict[str, Any]:
    trips = _trips(db, world.id)
    out = _out(trips, federation_id)
    feds = dict(db.query(GameFederationDB.id, GameFederationDB.name).filter_by(world_id=world.id))
    return {
        "cost": COST, "out": out, "reports": [t for t in trips.get(federation_id, []) if t["status"] != "out"],
        "shows": [] if out else [{"show_id": s.id, "name": s.name, "promotion": feds.get(s.federation_id),
                                  "date": s.game_date} for s in _shows(db, world, federation_id)],
        "people": [] if out else [{"wrestler_id": w.id, "name": w.name, "hears": _ear(stats), "spotted": _spot_chance(w)}
                                  for w, stats in _people(db, federation_id)],
    }


def send(db: Session, world: WorldDB, federation_id: str, show_id: str, wrestler_id: str) -> None:
    trips = _trips(db, world.id)
    if _out(trips, federation_id):
        raise ScoutTripError("You already have someone out.")
    show = next((s for s in _shows(db, world, federation_id) if s.id == show_id), None)
    if show is None:
        raise ScoutTripError("Pick a rival's show in the next two weeks.")
    pick = next((w for w, _ in _people(db, federation_id) if w.id == wrestler_id), None)
    if pick is None:
        raise ScoutTripError("Send someone from your own roster who is fit to travel.")
    if pick.id in _working(db, world.id, show.game_date):
        raise ScoutTripError(f"{pick.name} is working that night.")
    fed = db.get(GameFederationDB, federation_id)
    if (fed.budget or 0) < COST:
        raise ScoutTripError(f"The trip costs ${COST:,}.")
    fed.budget -= COST
    rival = db.get(GameFederationDB, show.federation_id)
    trips.setdefault(federation_id, []).insert(0, {
        "status": "out", "show_id": show.id, "show": show.name, "date": show.game_date, "rival_id": rival.id,
        "rival": rival.name, "wrestler_id": pick.id, "who": pick.name,
    })
    world_notes.save(db, world.id, KEY, {**trips, federation_id: trips[federation_id][:KEPT + 1]})


def tick(db: Session, world: WorldDB, today: str, private: Callable) -> None:
    """Anyone whose show has been and gone comes home with a report."""
    trips = _trips(db, world.id)
    changed = False
    for federation_id in sorted(trips):
        rows = trips[federation_id]
        for i, trip in enumerate(rows):
            if trip["status"] != "out" or trip["date"] > today:
                continue
            show = db.get(ShowDB, trip["show_id"])
            if show is not None and not show.is_completed and not show.is_canceled and trip["date"] == today:
                continue  # the show is still to come tonight
            rows[i] = _come_home(db, world, federation_id, trip, show, private)
            changed = True
    if changed:
        world_notes.save(db, world.id, KEY, trips)


def _come_home(db: Session, world: WorldDB, federation_id: str, trip: dict, show: Optional[ShowDB],
               private: Callable) -> dict:
    who = db.get(GameWrestlerDB, trip["wrestler_id"])
    if show is None or not show.is_completed or who is None:
        private(f"{trip['who']} went to scout {trip['show']}, but there was no show to see.", federation_ids=[federation_id])
        return {**trip, "status": "nothing", "lines": [], "names": []}
    stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=who.id).first()
    label = f"show-scout:{stable_key(federation_id)}:{stable_key(show.id)}"
    with rng.seeded(rng.world_seed(world), label, world.id):
        spotted = random.randint(1, 100) <= _spot_chance(who)
        lines, names = _look(db, world, show, _ear(stats) // (2 if spotted else 1))
    if spotted:
        lines.append(f"{who.name} was recognised and had to leave early.")
        _found_out(db, world, federation_id, trip, private)
    private(f"{who.name} is back from {trip['rival']}'s {trip['show']} with a report.", federation_ids=[federation_id])
    return {**trip, "status": "spotted" if spotted else "back", "lines": lines, "names": names}


def _look(db: Session, world: WorldDB, show: ShowDB, ear: int) -> tuple:
    """What a scout with this ear picks up: lines to read, and the people named as unhappy or running down."""
    def hears() -> bool:
        return random.randint(1, 100) <= ear

    rows = (db.query(GameWrestlerDB, ContractDB.end_date).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id)
            .filter(ContractDB.federation_id == show.federation_id, ContractDB.status == "active",
                    GameWrestlerDB.is_active.is_(True)).order_by(GameWrestlerDB.id).all())
    fit = [w for w, _ in rows if not w.is_injured]
    lines: List[str] = []
    names: List[dict] = []
    tired = [w for w in fit if (100 if w.condition is None else w.condition) < TIRED]
    if hears():
        average = sum(100 if w.condition is None else w.condition for w in fit) / len(fit) if fit else 0
        lines.append("The roster looks fresh." if average >= 80 else "They look worked but fine." if average >= 60
                     else "They're running on fumes.")
    heard = [w.name for w in sorted(tired, key=lambda w: (w.condition, w.id))[:3] if hears()]
    if heard:
        lines.append(f"Dead on their feet: {', '.join(heard)}.")
    out = [w.name for w, _ in rows if w.is_injured and hears()][:4]
    if out:
        lines.append(f"On the shelf: {', '.join(out)}.")
    low = sorted((w for w, _ in rows if (50 if w.morale is None else w.morale) < UNHAPPY), key=lambda w: (w.morale or 0, w.id))
    for w in low[:4]:
        if hears():
            lines.append(f"{w.name} was complaining to anyone who'd listen.")
            names.append({"id": w.id, "name": w.name, "why": "unhappy"})
    until = (date.fromisoformat(world.current_game_date) + timedelta(days=DEAL_DAYS)).isoformat()
    ending = sorted((end, w.id, w) for w, end in rows if end and world.current_game_date <= end <= until)
    for end, _, w in ending[:3]:
        if hears():
            lines.append(f"Word is {w.name}'s deal runs out in {date.fromisoformat(end).strftime('%B')}.")
            names.append({"id": w.id, "name": w.name, "why": "deal ending"})
    best = (db.query(MatchDB).join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .filter(ShowSegmentDB.show_id == show.id, MatchDB.match_rating.is_not(None))
            .order_by(MatchDB.match_rating.desc(), MatchDB.id).first())
    if best is not None:
        who = [n for (n,) in db.query(GameWrestlerDB.name).join(
            MatchParticipantDB, MatchParticipantDB.wrestler_id == GameWrestlerDB.id).filter(
            MatchParticipantDB.match_id == best.id, MatchParticipantDB.role == "competitor").order_by(GameWrestlerDB.name)]
        lines.append(f"The building was talking about {' and '.join(who)} on the way out.")
    return lines, names


def _found_out(db: Session, world: WorldDB, federation_id: str, trip: dict, private: Callable) -> None:
    rival = db.get(GameFederationDB, trip["rival_id"])
    if rival is None:
        return
    mine = db.get(GameFederationDB, federation_id)
    if rival.is_npc is False:
        private(f"Security spotted {trip['who']} of {mine.name} taking notes at {trip['show']}.", federation_ids=[rival.id])
        return
    from game_service import rival_service
    standing = rival_service._standing(db, rival.id, federation_id)
    if standing is None:
        return
    standing.regard = max(-100, standing.regard + SPOTTED_REGARD)
    rival_service._grudge(standing, trip["date"], f"sent {trip['who']} to spy on {trip['show']}", SPOTTED_REGARD)
