"""Injuries with weight.

An injury used to be a flag and a return date. Now it has a body part, picked
from the kind of offense that did the damage, and a severity from how long
they're out. The promoter decides what to do with it:

- rest (the default): they sit out until the return date;
- rush them back: they work now, at a reduced condition, and every match
  before the return date risks making it worse;
- write them off TV with an angle: they rest, a rival gets the blame (and a
  feud), and they come back to a pop.

Wrestlers booked at a low condition are more likely to get hurt.
"""

from __future__ import annotations

import random
from datetime import date, timedelta
from typing import Callable, Iterable, Optional

from sqlalchemy.orm import Session

from game_service import lookups, rng
from models.defaults import unless_none
from models.game_models import GameWrestlerDB, MatchDB, MatchParticipantDB, ShowDB, ShowSegmentDB, WorldDB
from models.ids import stable_key

BODY_PARTS = ("neck", "shoulder", "back", "ribs", "knee", "ankle", "head")
PARTS_BY_MOVE = {
    "power": ("back", "neck"),
    "aerial": ("knee", "ankle"),
    "brawling": ("head", "ribs"),
    "submission": ("shoulder", "knee"),
    "technical": ("shoulder", "neck"),
}
SEVERITIES = ("minor", "moderate", "severe")
# (roll below, shortest, longest) in weeks: 65% minor, 25% moderate, 10% severe, about four weeks on average.
LENGTHS = ((0.65, 1, 3), (0.90, 4, 8), (1.0, 9, 16))
PLANS = ("rest", "rush", "written_off", "time_off", "suspended", "left_town")

# Being booked worn down: full risk at 70+ condition, double at 30 or under.
SAFE_CONDITION = 70
WORN_CONDITION = 30
MAX_CONDITION_RISK = 2.0

RUSH_CONDITION_CAP = 60
RUSH_RISK = {"minor": 0.08, "moderate": 0.15, "severe": 0.3}
RUSH_RISK_STEP = 0.05
WORSE_WEEKS = {"minor": 3, "moderate": 6, "severe": 10}
RETURN_POP = 3
WRITE_OFF_HEAT = 15


def severity_for(weeks: int) -> str:
    if weeks <= 3:
        return "minor"
    if weeks <= 8:
        return "moderate"
    return "severe"


def weeks_out(rand: Callable[[], float] = random.random) -> int:
    """How long a match injury keeps someone out: most are knocks, a few cost a season."""
    roll, spread = rand(), rand()
    low, high = next(((low, high) for share, low, high in LENGTHS if roll < share), LENGTHS[-1][1:])
    return min(high, low + int(spread * (high - low + 1)))


def condition_risk(condition: Optional[int]) -> float:
    """How much more likely an injury is for someone booked worn down."""
    c = 100 if condition is None else condition
    if c >= SAFE_CONDITION:
        return 1.0
    if c <= WORN_CONDITION:
        return MAX_CONDITION_RISK
    return 1.0 + (MAX_CONDITION_RISK - 1.0) * (SAFE_CONDITION - c) / (SAFE_CONDITION - WORN_CONDITION)


def law_risk(world: Optional[WorldDB]) -> float:
    """How much more or less the ring hurts under this world's own laws (game_service.eras.laws). 1 in an ordinary world."""
    rules = (((world.world_config or {}).get("eras") or {}).get("rules") or {}) if world is not None else {}
    danger = rules.get("danger")
    return 1.0 if not isinstance(danger, (int, float)) else round(0.4 + 1.7 * max(0.0, min(1.0, danger)), 2)


def body_part(move_types: Iterable[str] = (), rand: Callable[[], float] = random.random) -> str:
    """The part the offense they took would hurt: mostly the most common kind, else anywhere."""
    counts: dict[str, int] = {}
    for kind in move_types:
        if kind in PARTS_BY_MOVE:
            counts[kind] = counts.get(kind, 0) + 1
    if counts:
        kind = max(sorted(counts), key=lambda k: counts[k])
        parts = PARTS_BY_MOVE[kind]
        return parts[int(rand() * len(parts)) % len(parts)]
    return BODY_PARTS[int(rand() * len(BODY_PARTS)) % len(BODY_PARTS)]


def _after(day: str, days: int) -> str:
    return (date.fromisoformat(day) + timedelta(days=days)).isoformat()


def _weeks_between(start: str, end: str) -> int:
    try:
        return max(1, round((date.fromisoformat(end) - date.fromisoformat(start)).days / 7))
    except (TypeError, ValueError):
        return 1


def injure(wrestler: GameWrestlerDB, game_date: Optional[str], weeks: int, *, cause: str,
           part: Optional[str] = None) -> dict:
    """Put a wrestler out with a body part and a severity. Returns the injury."""
    weeks = max(1, int(weeks))
    wrestler.is_injured = True
    wrestler.injury_return_date = _after(game_date, weeks * 7) if game_date else None
    injury = {
        "body_part": part or body_part(),
        "severity": severity_for(weeks),
        "weeks": weeks,
        "since": game_date,
        "cause": cause,
        "plan": "rest",
    }
    wrestler.injury = injury
    return injury


def describe(injury: Optional[dict]) -> Optional[str]:
    if not injury:
        return None
    if injury.get("plan") == "time_off":
        return "time off"
    if injury.get("plan") == "suspended":
        return "suspension"
    if injury.get("plan") == "left_town":
        return "out of town"
    return f"{injury.get('severity', 'an')} {injury.get('body_part', 'injury')} injury".strip()


def current(wrestler: GameWrestlerDB) -> Optional[dict]:
    """The injury on record, or a plain one for someone hurt before injuries had detail."""
    if wrestler.injury:
        return dict(wrestler.injury)
    if wrestler.is_injured:
        return {"body_part": None, "severity": None, "weeks": None, "since": None, "cause": None, "plan": "rest"}
    return None


# -- the promoter's call ----------------------------------------------------

def _check_hurt(wrestler: GameWrestlerDB, today: str) -> dict:
    if not wrestler.is_active:
        raise ValueError(f"{wrestler.name} isn't active.")
    injury = wrestler.injury or {}
    if not wrestler.is_injured or not wrestler.injury_return_date or wrestler.injury_return_date <= today:
        raise ValueError(f"{wrestler.name} isn't injured.")
    if injury.get("plan") == "written_off":
        raise ValueError(f"{wrestler.name} has been written off TV until they heal.")
    if injury.get("plan") == "time_off":
        raise ValueError(f"{wrestler.name} is on time off, not hurt.")
    if injury.get("plan") == "suspended":
        raise ValueError(f"{wrestler.name} is suspended, not hurt.")
    if injury.get("plan") == "left_town":
        raise ValueError(f"{wrestler.name} lost a loser leaves town match and is out of town, not hurt.")
    return injury


def rush_back(db: Session, world: WorldDB, wrestler: GameWrestlerDB, log_event: Callable) -> dict:
    """Clear them to work hurt until their return date. Each match before then risks making it worse."""
    today = world.current_game_date
    injury = dict(_check_hurt(wrestler, today) or {})
    injury.setdefault("severity", severity_for(_weeks_between(today, wrestler.injury_return_date)))
    injury.setdefault("body_part", body_part())
    injury.update(plan="rush", heals_on=wrestler.injury_return_date, rushed_matches=0)
    wrestler.injury = injury
    wrestler.is_injured = False
    wrestler.injury_return_date = None
    wrestler.condition = min(wrestler.condition if wrestler.condition is not None else 100, RUSH_CONDITION_CAP)
    log_event("injury_rushed", f"{wrestler.name} is back early, working through a {describe(injury)}.",
              [wrestler.id], 5)
    return injury


def write_off(db: Session, world: WorldDB, wrestler: GameWrestlerDB, federation_id: str,
              blamed: Optional[GameWrestlerDB], log_event: Callable) -> dict:
    """Write them off TV: someone gets the blame and a feud, and their return gets a pop."""
    from game_service import intent_service, storyline_service as sl_svc
    today = world.current_game_date
    injury = dict(_check_hurt(wrestler, today) or {})
    if injury.get("plan") == "rush":
        raise ValueError(f"{wrestler.name} is working hurt; rest them first.")
    if blamed is not None:
        if blamed.id == wrestler.id or blamed.world_id != wrestler.world_id:
            raise ValueError("Pick someone else to take the blame.")
        if intent_service.active_federation_id(db, world.id, blamed.id) != federation_id:
            raise ValueError("Blamed wrestler is not on this roster.")
    injury.update(plan="written_off", blamed_id=blamed.id if blamed else None)
    wrestler.injury = injury
    if blamed is not None:
        feud = sl_svc._find_storyline_between(
            db, wrestler.id, blamed.id, wrestler.world_id, federation_id=federation_id
        )
        if feud is not None:
            sl_svc.progress_storyline(db, feud, "attack", WRITE_OFF_HEAT)
        else:
            sl_svc.create_storyline(db, wrestler.world_id, federation_id, [wrestler.id, blamed.id],
                                    storyline_type="feud", game_date=today)
        text = f"{blamed.name} took out {wrestler.name}. They'll be back for revenge."
    else:
        text = f"{wrestler.name} was written off TV until they heal."
    log_event("injury_written_off", text, [wrestler.id] + ([blamed.id] if blamed else []), 6)
    return injury


def rest(world: WorldDB, wrestler: GameWrestlerDB, log_event: Callable) -> dict:
    """Pull someone who's working hurt back out until they heal."""
    injury = dict(wrestler.injury or {})
    if injury.get("plan") != "rush" or not injury.get("heals_on") or injury["heals_on"] <= world.current_game_date:
        raise ValueError(f"{wrestler.name} isn't working hurt.")
    wrestler.is_injured = True
    wrestler.injury_return_date = injury["heals_on"]
    injury.update(plan="rest", rushed_matches=0)
    injury.pop("heals_on", None)
    wrestler.injury = injury
    log_event("injury_rest", f"{wrestler.name} is resting until {wrestler.injury_return_date}.", [wrestler.id], 4)
    return injury


# -- each day ---------------------------------------------------------------

def _roll(world: WorldDB, label: str) -> float:
    with rng.seeded(rng.world_seed(world), label, world.id):
        return random.random()


def _matches_on(db: Session, wrestler_id: str, game_date: str) -> int:
    return (db.query(MatchParticipantDB).join(MatchDB, MatchDB.id == MatchParticipantDB.match_id)
            .join(ShowSegmentDB, ShowSegmentDB.match_id == MatchDB.id)
            .join(ShowDB, ShowDB.id == ShowSegmentDB.show_id)
            .filter(MatchParticipantDB.wrestler_id == wrestler_id, ShowDB.game_date == game_date,
                    MatchDB.is_completed.is_(True)).count())


def tick(db: Session, world: WorldDB, game_date: str, log_event: Callable) -> list[str]:
    """After the day's shows: working hurt can make an injury worse, and healed rushes end."""
    events = []
    hurt: list[GameWrestlerDB] = lookups.rows(db.query(GameWrestlerDB).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True),
        GameWrestlerDB.injury.isnot(None)).order_by(GameWrestlerDB.id))
    rushed = [w for w in hurt if (w.injury or {}).get("plan") == "rush"]
    for w in rushed:
        injury = dict(w.injury)
        if not injury.get("heals_on") or injury["heals_on"] <= game_date:
            w.injury = None
            continue
        matches = _matches_on(db, w.id, game_date)
        if not matches:
            continue
        injury["rushed_matches"] = injury.get("rushed_matches", 0) + matches
        severity = injury.get("severity") or "moderate"
        risk = RUSH_RISK.get(severity, RUSH_RISK["moderate"]) + RUSH_RISK_STEP * (injury["rushed_matches"] - 1)
        if _roll(world, f"injury-rush:{stable_key(w.id)}:{game_date}") < risk:
            worse = SEVERITIES[min(len(SEVERITIES) - 1, SEVERITIES.index(severity) + 1)] \
                if severity in SEVERITIES else "severe"
            w.is_injured = True
            w.injury_return_date = _after(injury["heals_on"], WORSE_WEEKS.get(severity, 6) * 7)
            injury.update(severity=worse, plan="rest", rushed_matches=0)
            injury.pop("heals_on", None)
            log_event("injury", f"{w.name} made their {injury.get('body_part') or 'injury'} worse working hurt. "
                      f"Out until {w.injury_return_date}.", [w.id], 7)
            events.append(f"{w.name} aggravated an injury")
        w.injury = injury
    return events


def on_return(wrestler: GameWrestlerDB) -> Optional[str]:
    """Clear the injury when they heal; a write-off comes back to a pop. Returns a line if it did."""
    injury = wrestler.injury or {}
    wrestler.injury = None
    if injury.get("plan") == "written_off":
        wrestler.popularity = min(100, unless_none(wrestler.popularity, 50) + RETURN_POP)
        return f"{wrestler.name} is back, and the crowd is glad to see them."
    if injury.get("plan") == "left_town":
        from game_service import stakes_service
        return stakes_service.on_return(wrestler)
    return None
