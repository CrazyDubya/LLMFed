"""
Guided first month: a short path for a promoter who is new to a world.

For their first thirty game days a promoter sees five goals (book a show, put
it on, sign someone, start a storyline, talk to someone backstage), one coach
line on Home saying what to do next, and nudges that point at a part of the
game when it starts to matter: a pay-per-view coming up, a contract about to
run out, an unhappy wrestler, the press waiting for answers. When the world
has a scenario, its goal is shown alongside.

The path starts the first time the promoter looks at it, so a promoter who
joins a running world gets a month of their own. A promotion that has already
run a few shows skips it. The state lives in the world's config, one entry per
promotion; nothing here changes the game.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Optional

from sqlalchemy.orm import Session

from models.game_models import (
    BackstageTalkDB, ContractDB, GameFederationDB, GameWrestlerDB, PressConferenceDB, ShowDB, StorylineDB, WorldDB,
)

CONFIG_KEY = "first_month"
DAYS = 30
VETERAN_SHOWS = 4  # a promotion that has run this many shows already knows the ropes
PPV_SOON_DAYS = 14
CONTRACT_SOON_DAYS = 30
UNHAPPY_MORALE = 40

# (key, label, coach line, screen)
GOALS = (
    ("book_show", "Book a show", "Start by booking a weekly show. Shows are where everything else pays off.",
     "shows"),
    ("run_show", "Put on your first show", "Fill the card and run the show. The crowd and the press react to it.",
     "shows"),
    ("sign", "Sign a free agent", "Your roster is thin at the start. Sign a free agent who fits your style.",
     "freeagents"),
    ("storyline", "Start a storyline", "Give the fans a reason to come back: start a storyline between two "
                                       "wrestlers.", "storylines"),
    ("talk", "Talk to someone backstage", "Wrestlers have wants. Sit one down backstage and hear them out.",
     "talent"),
)


def _days_between(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _counts(db: Session, world_id: str, fed_id: str) -> dict:
    shows = db.query(ShowDB).filter(ShowDB.world_id == world_id, ShowDB.federation_id == fed_id,
                                    ~ShowDB.is_canceled)
    return {
        "book_show": shows.count(),
        "run_show": shows.filter(ShowDB.is_completed).count(),
        "sign": db.query(ContractDB).filter(ContractDB.world_id == world_id, ContractDB.federation_id == fed_id).count(),
        "storyline": db.query(StorylineDB).filter(StorylineDB.world_id == world_id,
                                                  StorylineDB.federation_id == fed_id).count(),
        "talk": db.query(BackstageTalkDB).filter(BackstageTalkDB.world_id == world_id,
                                                 BackstageTalkDB.federation_id == fed_id).count(),
    }


def _all(world: WorldDB) -> dict:
    value = (world.world_config or {}).get(CONFIG_KEY)
    return dict(value) if isinstance(value, dict) else {}


def _save(world: WorldDB, fed_id: str, state: dict) -> None:
    config = dict(world.world_config or {})
    entries = _all(world)
    entries[fed_id] = state
    config[CONFIG_KEY] = entries
    world.world_config = config


def state(world: WorldDB, fed_id: str) -> Optional[dict]:
    found = _all(world).get(fed_id)
    return dict(found) if isinstance(found, dict) else None


def ensure(db: Session, world: WorldDB, fed_id: str) -> bool:
    """Start the path the first time a promoter looks at it. True if anything changed."""
    if state(world, fed_id) is not None:
        return False
    counts = _counts(db, world.id, fed_id)
    veteran = counts["run_show"] >= VETERAN_SHOWS
    _save(world, fed_id, {"started": world.current_game_date, "baseline": counts,
                          "status": "skipped" if veteran else "active"})
    return True


def dismiss(world: WorldDB, fed_id: str) -> None:
    s = state(world, fed_id)
    if s is None:
        raise ValueError("First month not found")
    if s["status"] != "active":
        raise ValueError("Your first month is already over")
    s["status"] = "dismissed"
    _save(world, fed_id, s)


def _nudges(db: Session, world: WorldDB, fed: GameFederationDB) -> list[dict]:
    today = world.current_game_date
    out = []
    conf = db.query(PressConferenceDB).filter(PressConferenceDB.federation_id == fed.id,
                                              PressConferenceDB.status == "open").first()
    if conf is not None:
        show = db.get(ShowDB, conf.show_id)
        out.append({"key": "press", "screen": "news", "urgent": True,
                    "text": f"The press wants your answers after {show.name if show else 'the show'}, "
                            f"by {conf.expires_date}. They're on the News screen."})
    soon = (date.fromisoformat(today) + timedelta(days=CONTRACT_SOON_DAYS)).isoformat()
    ending = db.query(ContractDB, GameWrestlerDB).join(GameWrestlerDB, GameWrestlerDB.id == ContractDB.wrestler_id) \
        .filter(ContractDB.federation_id == fed.id, ContractDB.status == "active", ContractDB.end_date.isnot(None),
                ContractDB.end_date >= today, ContractDB.end_date <= soon).order_by(ContractDB.end_date).first()
    if ending is not None:
        c, w = ending
        out.append({"key": "renewal", "screen": "talent", "urgent": True,
                    "text": f"{w.name}'s deal ends {c.end_date}. You can talk renewal in Talent Offers."})
    from game_service.ppv_calendar_service import get_next_ppv
    ppv = get_next_ppv(db, fed.id, today)
    if ppv is not None and _days_between(today, ppv.scheduled_date) <= PPV_SOON_DAYS:
        out.append({"key": "ppv", "screen": "shows", "urgent": False,
                    "text": f"{ppv.name} is on {ppv.scheduled_date}. Build its card on the Shows screen."})
    sad = db.query(GameWrestlerDB).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.federation_id == fed.id, ContractDB.status == "active",
        GameWrestlerDB.morale < UNHAPPY_MORALE).order_by(GameWrestlerDB.morale, GameWrestlerDB.id).first()
    if sad is not None:
        out.append({"key": "morale", "screen": "talent", "urgent": False,
                    "text": f"{sad.name} is unhappy. A backstage talk could help."})
    return out


def view(db: Session, world: WorldDB, fed_id: str) -> dict:
    s = state(world, fed_id)
    fed = db.get(GameFederationDB, fed_id)
    if s is None or fed is None:
        return {"status": "not_started"}
    day = _days_between(s["started"], world.current_game_date) + 1
    ends = (date.fromisoformat(s["started"]) + timedelta(days=DAYS - 1)).isoformat()
    counts = _counts(db, world.id, fed_id)
    base = s.get("baseline") or {}
    goals = [{"key": key, "label": label, "screen": screen, "done": counts[key] > base.get(key, 0)}
             for key, label, _coach, screen in GOALS]
    status = s["status"]
    if status == "active" and (day > DAYS or all(g["done"] for g in goals)):
        status = "done"
    from game_service import scenario_service
    sc = scenario_service.progress(db, world)
    scenario = ({"title": sc["title"], "goal": sc["goal"], "deadline": sc["deadline"]}
                if sc and sc.get("federation_id") == fed_id and sc.get("status") == "active" else None)
    result = {"status": status, "started": s["started"], "ends": ends, "day": min(day, DAYS), "days": DAYS,
              "goals": goals, "nudges": [], "coach": None, "scenario": scenario}
    if status != "active":
        return result
    nudges = _nudges(db, world, fed)
    result["nudges"] = nudges
    urgent = next((n for n in nudges if n["urgent"]), None)
    todo = next((g for g in goals if not g["done"]), None)
    if urgent is not None:
        result["coach"] = {"text": urgent["text"], "screen": urgent["screen"]}
    elif todo is not None:
        coach = next(c for key, _label, c, _screen in GOALS if key == todo["key"])
        result["coach"] = {"text": coach, "screen": todo["screen"]}
    elif nudges:
        result["coach"] = {"text": nudges[0]["text"], "screen": nudges[0]["screen"]}
    return result
