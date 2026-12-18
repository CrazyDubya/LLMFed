"""Scenarios: hand-made starts with a goal and a deadline.

Each scenario is a premise for the world (built by game_service.world_blueprint
with the rules, so it works with AI storytelling off), a starting position for
the host's promotion, and a goal to reach before a deadline. The world's
ticker checks the goal every day; the result stays in the world's config.

A scenario is played by the world's first promoter (the host's promotion).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional


from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

CONFIG_KEY = "scenario"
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


def get(scenario_id: Optional[str]) -> Optional[Scenario]:
    return _BY_ID.get(scenario_id or "")


def catalog() -> List[Dict[str, Any]]:
    return [{
        "id": s.id, "title": s.title, "pitch": s.pitch, "goal": s.goal, "weeks": s.weeks,
        "start_budget": s.start_budget, "start_prestige": s.start_prestige,
    } for s in SCENARIOS]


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
    })


async def attach_player(db: AsyncSession, world: WorldDB, player: PlayerDB) -> None:
    """The host's promotion takes the scenario's starting position."""
    state = _state(world)
    if not state or state.get("federation_id"):
        return
    scenario = get(state.get("id"))
    if scenario is None:
        return
    if player.player_type != "promoter" or not player.federation_id:
        raise ValueError("Scenarios are played as a promoter")
    fed = await db.get(GameFederationDB, player.federation_id)
    fed.budget = scenario.start_budget
    fed.prestige = scenario.start_prestige
    await db.flush()
    state["federation_id"] = fed.id
    state["baseline"] = await _value(db, world, fed, scenario.kind)
    _save(world, state)


def _fans(fed: GameFederationDB) -> int:
    from game_service import fan_service

    if not fed.fan_base_snapshot:
        return 0
    try:
        return fan_service.fan_base_from_json(fed.fan_base_snapshot).total_population
    except (KeyError, TypeError, ValueError):
        return 0


async def _value(db: AsyncSession, world: WorldDB, fed: GameFederationDB, kind: str) -> float:
    if kind == "budget":
        return round(float(fed.budget or 0), 2)
    if kind == "prestige":
        return float(fed.prestige or 0)
    if kind == "fans_multiple":
        return float(_fans(fed))
    if kind == "prestige_rank":
        higher = (await db.scalar(select(func.count()).select_from(GameFederationDB).where(GameFederationDB.world_id == world.id, GameFederationDB.id != fed.id, GameFederationDB.prestige >= (fed.prestige or 0))) or 0)
        return float(higher + 1)
    if kind == "star":
        top = (await db.execute(select(GameWrestlerDB.popularity).join(ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id).where(ContractDB.federation_id == fed.id, ContractDB.status == "active").order_by(GameWrestlerDB.popularity.desc()))).first()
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


async def progress(db: AsyncSession, world: WorldDB) -> Optional[Dict[str, Any]]:
    """Where the scenario stands, or None if the world has none."""
    state = _state(world)
    if not state:
        return None
    scenario = get(state.get("id"))
    fed = await db.get(GameFederationDB, state["federation_id"]) if state.get("federation_id") else None
    current = await _value(db, world, fed, state["kind"]) if fed is not None else None
    today = world.current_game_date
    days_left = max(0, (datetime.strptime(state["deadline"], "%Y-%m-%d")
                        - datetime.strptime(today, "%Y-%m-%d")).days)
    return {
        **state,
        "pitch": scenario.pitch if scenario else None,
        "federation_name": fed.name if fed is not None else None,
        "current": current,
        "fraction": round(_fraction(state, current), 3) if current is not None else 0.0,
        "days_left": days_left if state["status"] == ACTIVE else 0,
    }


async def check(db: AsyncSession, world: WorldDB, today: str) -> Optional[str]:
    """Settle the scenario if today decides it. Returns a line for the day's feed, or None."""
    state = _state(world)
    if not state or state.get("status") != ACTIVE or not state.get("federation_id"):
        return None
    fed = await db.get(GameFederationDB, state["federation_id"])
    if fed is None:
        return None
    scenario = get(state.get("id"))
    current = await _value(db, world, fed, state["kind"])
    if _met(state, current):
        state.update(status=WON, finished_on=today,
                     result=f"{fed.name} did it: {state['goal'].lower()} by {today}.")
    elif scenario is not None and scenario.bankrupt_loses and (fed.budget or 0) < 0:
        state.update(status=LOST, finished_on=today, result=f"{fed.name} went broke on {today}.")
    elif today >= state["deadline"]:
        state.update(status=LOST, finished_on=today,
                     result=f"Time ran out on {today}: {state['goal'].lower()} wasn't reached.")
    else:
        return None
    _save(world, state)
    return f"[SCENARIO] {state['title']}: {state['result']}"
