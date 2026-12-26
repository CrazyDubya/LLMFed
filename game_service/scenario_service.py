"""Scenarios: hand-made starts with a goal and a deadline.

Each scenario is a premise for the world (built by game_service.world_blueprint
with the rules, so it works with AI storytelling off), a starting position for
the host's promotion, and a goal to reach before a deadline. The world's
ticker checks the goal every day; the result stays in the world's config.

A scenario is played by the world's first promoter (the host's promotion).

A host can also write their own (``CustomScenario``): the start, one of the same
goals and a deadline. The setup screen saves it as a small file to share. A file
is only data: every field is checked here, and the goal line is written by the
game so it always says what is really being measured.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Dict, List, Mapping, Optional

from sqlalchemy.orm import Session

from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB
from models.scenario_schemas import CustomScenario

CONFIG_KEY = "scenario"
CAMPAIGN_ID = "campaign"  # five chapters in a row (game_service.campaign_service)
ACTIVE, WON, LOST = "active", "won", "lost"


@dataclass(frozen=True)
class Scenario:
    id: str
    title: str
    pitch: str
    premise: str
    weeks: int
    kind: str  # budget | prestige_rank | fans_multiple | star | prestige
    target: float
    goal: str
    start_budget: float = 50000.0
    start_prestige: int = 20
    bankrupt_loses: bool = False


SCENARIOS: List[Scenario] = [
    Scenario(
        id="profit_year", title="Turn a profit in a year",
        pitch="You've bought a struggling small-town promotion with $25,000 left in the bank.",
        premise="a struggling independent promotion in a small town", weeks=52,
        kind="budget", target=60000, goal="Have $60,000 in the bank",
        start_budget=25000, start_prestige=15, bankrupt_loses=True,
    ),
    Scenario(
        id="ratings_war", title="Win the ratings war",
        pitch="Wrestling is booming on national TV and you're the upstart with deep pockets.",
        premise="the monday night ratings war boom on national tv", weeks=39,
        kind="prestige_rank", target=1, goal="Be the most prestigious promotion",
        start_budget=150000, start_prestige=45,
    ),
    Scenario(
        id="territory", title="Run the territory",
        pitch="It's 1985. Every region has its own promotion, and yours is the new one in town.",
        premise="1985 territory days", weeks=39,
        kind="fans_multiple", target=2.0, goal="Double your fan base",
        start_budget=40000, start_prestige=20,
    ),
    Scenario(
        id="make_a_star", title="Make a star",
        pitch="A strong style scene where respect is earned in the ring. Build someone the fans believe in.",
        premise="strong style japan puroresu", weeks=26,
        kind="star", target=80, goal="Have a wrestler on your roster reach 80 popularity",
        start_budget=60000, start_prestige=25,
    ),
    Scenario(
        id="keep_the_lights_on", title="Keep the lights on",
        pitch="A dying hardcore indie with $10,000 and a bingo hall. Don't go broke.",
        premise="a dying hardcore indie in a bingo hall", weeks=26,
        kind="prestige", target=35, goal="Reach 35 prestige without going broke",
        start_budget=10000, start_prestige=10, bankrupt_loses=True,
    ),
]

_BY_ID = {s.id: s for s in SCENARIOS}


CUSTOM_ID = "custom"


def goal_line(kind: str, target: float) -> str:
    if kind == "budget":
        return f"Have ${target:,.0f} in the bank"
    if kind == "prestige":
        return f"Reach {target:.0f} prestige"
    if kind == "prestige_rank":
        return "Be the most prestigious promotion" if target <= 1 else f"Be in the top {target:.0f} for prestige"
    if kind == "fans_multiple":
        return f"Grow your fan base to {target:g} times its size"
    return f"Have a wrestler on your roster reach {target:.0f} popularity"


def from_custom(data: Mapping[str, Any]) -> Scenario:
    """A host's own scenario, checked, with a goal line written by the game."""
    own = CustomScenario.model_validate(data)
    goal = goal_line(own.kind, own.target) + (" without going broke" if own.bankrupt_loses else "")
    return Scenario(
        id=CUSTOM_ID, title=own.title, pitch=own.pitch, premise=own.premise, weeks=own.weeks, kind=own.kind,
        target=own.target, goal=goal, start_budget=own.start_budget, start_prestige=own.start_prestige,
        bankrupt_loses=own.bankrupt_loses,
    )


def get(scenario_id: Optional[str]) -> Optional[Scenario]:
    if scenario_id == CAMPAIGN_ID:
        from game_service.campaign_service import CHAPTERS
        return CHAPTERS[0]
    return _BY_ID.get(scenario_id or "")


def catalog() -> List[Dict[str, Any]]:
    from game_service.campaign_service import CHAPTERS
    campaign = replace(
        CHAPTERS[0], title="The long climb: a campaign",
        pitch="Five chapters, from a bingo hall to the top. Your name and your most loyal wrestlers come with you.")
    return [{
        "id": s.id, "title": s.title, "pitch": s.pitch, "goal": s.goal, "weeks": s.weeks,
        "start_budget": s.start_budget, "start_prestige": s.start_prestige,
        "chapters": len(CHAPTERS) if s.id == CAMPAIGN_ID else 1,
    } for s in [*SCENARIOS, campaign]]


def _state(world: WorldDB) -> Optional[Dict[str, Any]]:
    value = (world.world_config or {}).get(CONFIG_KEY)
    return dict(value) if isinstance(value, dict) else None


def _save(world: WorldDB, state: Dict[str, Any]) -> None:
    config = dict(world.world_config or {})
    config[CONFIG_KEY] = state
    world.world_config = config


def _plus_weeks(date: str, weeks: int) -> str:
    return (datetime.strptime(date, "%Y-%m-%d") + timedelta(weeks=weeks)).strftime("%Y-%m-%d")


def start(world: WorldDB, scenario: Scenario) -> None:
    """Record the scenario on a new world; its promotion is attached when the host joins."""
    _save(world, {
        "id": scenario.id, "title": scenario.title, "goal": scenario.goal, "kind": scenario.kind,
        "target": scenario.target, "start_date": world.current_game_date,
        "deadline": _plus_weeks(world.current_game_date, scenario.weeks),
        "federation_id": None, "baseline": None, "status": ACTIVE, "finished_on": None, "result": None,
        "pitch": scenario.pitch, "bankrupt_loses": scenario.bankrupt_loses,
        "start_budget": scenario.start_budget, "start_prestige": scenario.start_prestige,
    })


def attach_player(db: Session, world: WorldDB, player: PlayerDB) -> None:
    """The host's promotion takes the scenario's starting position."""
    state = _state(world)
    if not state or state.get("federation_id"):
        return
    known = get(state.get("id"))  # worlds made before the start was saved with the scenario
    budget = state.get("start_budget", known.start_budget if known else None)
    prestige = state.get("start_prestige", known.start_prestige if known else None)
    kind = state.get("kind", known.kind if known else None)
    if budget is None or prestige is None or kind is None:
        return
    if player.player_type != "promoter" or not player.federation_id:
        raise ValueError("Scenarios are played as a promoter")
    fed = db.get(GameFederationDB, player.federation_id)
    fed.budget = float(budget)
    fed.prestige = int(prestige)
    db.flush()
    state["federation_id"] = fed.id
    state["baseline"] = _value(db, world, fed, kind)
    _save(world, state)


def _fans(fed: GameFederationDB) -> int:
    from game_service import fan_service

    if not fed.fan_base_snapshot:
        return 0
    try:
        return fan_service.fan_base_from_json(fed.fan_base_snapshot).total_population
    except (KeyError, TypeError, ValueError):
        return 0


def _value(db: Session, world: WorldDB, fed: GameFederationDB, kind: str) -> float:
    if kind == "budget":
        return round(float(fed.budget or 0), 2)
    if kind == "prestige":
        return float(fed.prestige or 0)
    if kind == "fans_multiple":
        return float(_fans(fed))
    if kind == "prestige_rank":
        higher = db.query(GameFederationDB).filter(
            GameFederationDB.world_id == world.id, GameFederationDB.id != fed.id,
            GameFederationDB.prestige >= (fed.prestige or 0),
        ).count()
        return float(higher + 1)
    if kind == "star":
        top = db.query(GameWrestlerDB.popularity).join(
            ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
        ).filter(
            ContractDB.federation_id == fed.id, ContractDB.status == "active",
        ).order_by(GameWrestlerDB.popularity.desc()).first()
        return float(top[0] if top and top[0] is not None else 0)
    raise ValueError(f"Unknown goal: {kind}")


def _met(state: Dict[str, Any], current: float) -> bool:
    kind, target = state["kind"], float(state["target"])
    if kind == "prestige_rank":
        return current <= target
    if kind == "fans_multiple":
        baseline = float(state.get("baseline") or 0)
        return baseline > 0 and current >= baseline * target
    return current >= target


def _fraction(state: Dict[str, Any], current: float) -> float:
    kind, target = state["kind"], float(state["target"])
    if kind == "prestige_rank":
        return 1.0 if current <= target else max(0.0, 1.0 - (current - target) / 5)
    if kind == "fans_multiple":
        baseline = float(state.get("baseline") or 0)
        if baseline <= 0:
            return 0.0
        return max(0.0, min(1.0, (current - baseline) / (baseline * (target - 1))))
    baseline = float(state.get("baseline") or 0)
    if target <= baseline:
        return 1.0 if current >= target else 0.0
    return max(0.0, min(1.0, (current - baseline) / (target - baseline)))


def progress(db: Session, world: WorldDB) -> Optional[Dict[str, Any]]:
    """Where the scenario stands, or None if the world has none."""
    state = _state(world)
    if not state:
        return None
    scenario = get(state.get("id"))
    fed = db.get(GameFederationDB, state["federation_id"]) if state.get("federation_id") else None
    current = _value(db, world, fed, state["kind"]) if fed is not None else None
    today = world.current_game_date
    days_left = max(0, (datetime.strptime(state["deadline"], "%Y-%m-%d")
                        - datetime.strptime(today, "%Y-%m-%d")).days)
    return {
        **state,
        "pitch": state.get("pitch") or (scenario.pitch if scenario else None),
        "federation_name": fed.name if fed is not None else None,
        "current": current,
        "fraction": round(_fraction(state, current), 3) if current is not None else 0.0,
        "days_left": days_left if state["status"] == ACTIVE else 0,
    }


def check(db: Session, world: WorldDB, today: str) -> Optional[str]:
    """Settle the scenario if today decides it. Returns a line for the day's feed, or None."""
    state = _state(world)
    if not state or state.get("status") != ACTIVE or not state.get("federation_id"):
        return None
    fed = db.get(GameFederationDB, state["federation_id"])
    if fed is None:
        return None
    scenario = get(state.get("id"))
    broke_loses = state.get("bankrupt_loses", scenario.bankrupt_loses if scenario else False)
    current = _value(db, world, fed, state["kind"])
    if _met(state, current):
        state.update(status=WON, finished_on=today,
                     result=f"{fed.name} did it: {state['goal'].lower()} by {today}.")
    elif broke_loses and (fed.budget or 0) < 0:
        state.update(status=LOST, finished_on=today, result=f"{fed.name} went broke on {today}.")
    elif today >= state["deadline"]:
        state.update(status=LOST, finished_on=today,
                     result=f"Time ran out on {today}: {state['goal'].lower()} wasn't reached.")
    else:
        return None
    _save(world, state)
    return f"[SCENARIO] {state['title']}: {state['result']}"
