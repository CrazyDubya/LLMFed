"""What an owner tells their franchise: how to think when they aren't there.

Guidance is one row per promotion. It holds what they care about, how bold to
be, hard limits, people to protect or build around, and the kinds of decision
the owner keeps for themself. Only the owner reads it: rivals never see it.

Three modes say when it is used:

* ``cards`` (the default): as the game has always done. When a shared world's
  clock runs out, empty cards are filled and Locker Room requests answered.
* ``away``: the whole franchise is run for as long as the owner is away.
* ``on``: the franchise always runs itself, with the owner free to step in.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

from sqlalchemy.orm import Session

from game_service import lookups
from game_service.franchise.deciding import DEFAULT_WEIGHT, FACTORS, MAX_WEIGHT
from models.franchise_models import FranchiseGuidanceDB
from models.game_models import GameFederationDB, GameWrestlerDB

MODES = ("cards", "away", "on")
MAX_PEOPLE = 20
MAX_NOTES = 600

# The kinds of decision an owner can keep for themself.
KINDS = {
    "season_plan": "The plan for the year",
    "signing": "Signing wrestlers",
    "buyout": "Buying a rival's wrestler",
    "renewal": "New deals for your own wrestlers",
    "request": "Locker Room requests",
    "incident": "Trouble backstage",
    "feud": "Starting feuds",
    "push": "Who gets pushed",
    "business": "Prices, production, TV and sponsors",
    "school": "The wrestling school",
    "deal": "Deals with other promoters",
    "culture": "How the locker room is run",
}
# Cards and show dates can't wait for an answer: a show with no card is a lost night.

DEFAULTS: Dict[str, Any] = {
    "priorities": {f: DEFAULT_WEIGHT for f in FACTORS},
    "boldness": 5,
    "limits": {"cash_floor": 10_000.0, "payroll_max": None, "salary_max": None, "roster_min": 10, "roster_max": 20},
    "protect": [],
    "build_around": [],
    "avoid": [],
    "ask_me": [],
    "if_no_answer": "decide",  # decide (take the pick) or leave (let it go)
    "answer_days": 7,
    "notes": "",
}


class GuidanceError(ValueError):
    """Guidance that can't be saved; the message is for the owner."""


def _number(value: Any, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise GuidanceError(f"{what} is a number from {low:g} to {high:g}.")
    return value


def _money(value: Any, what: str) -> Optional[float]:
    return None if value is None else float(_number(value, what, 0, 1_000_000_000_000))


def _people(db: Session, world_id: str, value: Any, what: str) -> List[str]:
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise GuidanceError(f"{what} is a list of wrestlers.")
    ids = list(dict.fromkeys(value))
    if len(ids) > MAX_PEOPLE:
        raise GuidanceError(f"{what} holds {MAX_PEOPLE} wrestlers at most.")
    if ids:
        known = {i for (i,) in db.query(GameWrestlerDB.id).filter(
            GameWrestlerDB.world_id == world_id, GameWrestlerDB.id.in_(ids))}
        if len(known) != len(ids):
            raise GuidanceError("One of those wrestlers isn't in this world.")
    return ids


def clean(db: Session, world_id: str, changes: Dict[str, Any], base: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """``base`` with ``changes`` applied and checked. Unknown fields are refused."""
    out = merged(base)
    for key, value in changes.items():
        if key == "priorities":
            if not isinstance(value, dict) or not set(value) <= set(FACTORS):
                raise GuidanceError(f"Priorities are {', '.join(FACTORS)}.")
            out[key] = {**out[key], **{f: _number(v, "A priority", 0, MAX_WEIGHT) for f, v in value.items()}}
        elif key == "boldness":
            out[key] = _number(value, "Boldness", 0, MAX_WEIGHT)
        elif key == "limits":
            if not isinstance(value, dict) or not set(value) <= set(DEFAULTS["limits"]):
                raise GuidanceError("Unknown limit.")
            limits = dict(out[key])
            for name, amount in value.items():
                if name in ("roster_min", "roster_max"):
                    limits[name] = int(_number(amount, "A roster limit", 2, 60))
                elif name == "cash_floor":
                    limits[name] = _money(amount, "The cash to keep") or 0.0
                else:
                    limits[name] = _money(amount, "A pay limit")
            if limits["roster_min"] > limits["roster_max"]:
                raise GuidanceError("The smallest roster can't be more than the largest.")
            out[key] = limits
        elif key in ("protect", "build_around", "avoid"):
            out[key] = _people(db, world_id, value, {"protect": "Protect", "build_around": "Build around",
                                                     "avoid": "Never sign"}[key])
        elif key == "ask_me":
            if not isinstance(value, list) or not set(value) <= set(KINDS):
                raise GuidanceError("That isn't a decision you can keep for yourself.")
            out[key] = [k for k in KINDS if k in value]
        elif key == "if_no_answer":
            if value not in ("decide", "leave"):
                raise GuidanceError("With no answer, it can decide for you or leave it.")
            out[key] = value
        elif key == "answer_days":
            out[key] = int(_number(value, "Days to answer", 1, 60))
        elif key == "notes":
            out[key] = str(value or "").strip()[:MAX_NOTES]
        else:
            raise GuidanceError(f"Unknown guidance: {key}.")
    if set(out["avoid"]) & (set(out["protect"]) | set(out["build_around"])):
        raise GuidanceError("Someone can't be both wanted and never signed.")
    return out


def merged(stored: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Stored guidance with every default filled in."""
    stored = stored or {}
    out = {}
    for key, default in DEFAULTS.items():
        value = stored.get(key, default)
        out[key] = {**default, **value} if isinstance(default, dict) and isinstance(value, dict) else \
            list(value) if isinstance(value, list) else value
    return out


def row(db: Session, federation_id: str) -> Optional[FranchiseGuidanceDB]:
    return lookups.one(db, FranchiseGuidanceDB, federation_id=federation_id)


def get_or_create(db: Session, fed: GameFederationDB) -> FranchiseGuidanceDB:
    found = row(db, fed.id)
    if found is None:
        found = FranchiseGuidanceDB(world_id=fed.world_id, federation_id=fed.id, mode="cards", guidance={}, memory={})
        db.add(found)
        db.flush()
    return found


def save(db: Session, fed: GameFederationDB, *, mode: Optional[str] = None,
         changes: Optional[Dict[str, Any]] = None) -> FranchiseGuidanceDB:
    if mode is not None and mode not in MODES:
        raise GuidanceError(f"Autopilot is one of {', '.join(MODES)}.")
    found = get_or_create(db, fed)
    if changes:
        found.guidance = clean(db, fed.world_id, changes, found.guidance)
    if mode is not None:
        found.mode = mode
    db.flush()
    return found


def remember(found: FranchiseGuidanceDB, **changes: Any) -> None:
    """Note something for the days ahead. None forgets it."""
    memory = {**(found.memory or {}), **changes}
    found.memory = {k: v for k, v in memory.items() if v is not None}


def names(db: Session, ids: Iterable[str]) -> Dict[str, str]:
    ids = [i for i in ids if i]
    if not ids:
        return {}
    return dict(db.query(GameWrestlerDB.id, GameWrestlerDB.name).filter(GameWrestlerDB.id.in_(ids)).all())


def view(db: Session, fed: GameFederationDB) -> Dict[str, Any]:
    """Guidance as its owner sees it."""
    found = row(db, fed.id)
    guidance = merged(found.guidance if found else None)
    people = names(db, guidance["protect"] + guidance["build_around"] + guidance["avoid"])
    memory = (found.memory if found else None) or {}
    return {
        "federation_id": fed.id, "mode": found.mode if found else "cards", "guidance": guidance,
        "people": people, "kinds": KINDS, "factors": list(FACTORS), "plan": memory.get("plan"),
    }
