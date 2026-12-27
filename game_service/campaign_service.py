"""The campaign: five scenarios in a row, played by the same promoter.

Each chapter is its own world with its own goal. When one ends, the host opens
the next and three things come along:

- **Reputation:** most of the prestige the promotion had when the chapter ended.
- **Loyal wrestlers:** up to three who are happy there. They keep their looks,
  skills and career, but have to win over a new crowd.
- **A little money:** a tenth of what was in the bank, up to a limit.

A chapter that's lost can be tried again from where it started. The story so far
is kept in the world's settings, so nothing links the worlds but that.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import world_notes
from game_service.scenario_service import ACTIVE, CAMPAIGN_ID, CONFIG_KEY as SCENARIO_KEY, WON, Scenario, goal_line
from models.defaults import unless_none
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB, WrestlerStatsDB

CONFIG_KEY = "campaign"
PACKED_KEY = "campaign_followers"  # who came along, kept in case the chapter is tried again
SETTINGS_KEPT = ("llm", "intergender")
LOYAL = 3
HAPPY = 60  # morale needed to follow you
REPUTATION_KEPT = 0.8
MONEY_KEPT, MONEY_LIMIT = 0.10, 25_000.0
NEW_CROWD = 15  # popularity a follower loses in front of a new crowd
DEAL_WEEKS = 26

CHAPTERS: List[Scenario] = [
    Scenario(
        id=CAMPAIGN_ID, title="Chapter 1: The bingo hall",
        pitch="Ten thousand dollars, a rented hall and a borrowed ring. Get people talking.",
        premise="a dying indie in a small town bingo hall", weeks=26,
        kind="prestige", target=30, goal="Reach 30 prestige without going broke",
        start_budget=15000, start_prestige=10, bankrupt_loses=True,
    ),
    Scenario(
        id=CAMPAIGN_ID, title="Chapter 2: One name on the poster",
        pitch="People know the promotion. Now they need somebody to buy a ticket for.",
        premise="an independent promotion building its first star", weeks=26,
        kind="star", target=70, goal=goal_line("star", 70),
        start_budget=40000, start_prestige=20,
    ),
    Scenario(
        id=CAMPAIGN_ID, title="Chapter 3: On the road",
        pitch="One town can't pay for this. Take the show to the next one, and the one after.",
        premise="a touring promotion crossing the regions", weeks=39,
        kind="fans_multiple", target=2.0, goal=goal_line("fans_multiple", 2.0),
        start_budget=60000, start_prestige=30,
    ),
    Scenario(
        id=CAMPAIGN_ID, title="Chapter 4: Pay the bills",
        pitch="The buildings are bigger and so are the invoices. Show it can be a business.",
        premise="a growing national promotion with big bills", weeks=39,
        kind="budget", target=200000, goal=goal_line("budget", 200000) + " without going broke",
        start_budget=80000, start_prestige=40, bankrupt_loses=True,
    ),
    Scenario(
        id=CAMPAIGN_ID, title="Chapter 5: The top of the mountain",
        pitch="There's one promotion left ahead of you, and they've noticed.",
        premise="the monday night ratings war on national tv", weeks=52,
        kind="prestige_rank", target=1, goal=goal_line("prestige_rank", 1),
        start_budget=150000, start_prestige=50,
    ),
]


def _state(world: WorldDB) -> Optional[Dict[str, Any]]:
    value = (world.world_config or {}).get(CONFIG_KEY)
    return dict(value) if isinstance(value, dict) else None


def _save(world: WorldDB, state: Dict[str, Any]) -> None:
    world.world_config = {**(world.world_config or {}), CONFIG_KEY: state}


def begin(world: WorldDB, chapter: int = 1, past: Optional[List[Dict[str, Any]]] = None,
          brought: Optional[Dict[str, Any]] = None) -> None:
    """Mark a new world as a chapter of the campaign."""
    _save(world, {"chapter": chapter, "past": list(past or []), "brought": brought or {}, "next_world_id": None})


def _own(db: Session, world: WorldDB) -> Optional[GameFederationDB]:
    fed_id = ((world.world_config or {}).get(SCENARIO_KEY) or {}).get("federation_id")
    return db.get(GameFederationDB, fed_id) if fed_id else None


def followers(db: Session, world: WorldDB, fed: GameFederationDB) -> List[GameWrestlerDB]:
    """Who would come along, the most loyal first."""
    rows = db.query(GameWrestlerDB, WrestlerStatsDB.loyalty).join(
        ContractDB, ContractDB.wrestler_id == GameWrestlerDB.id,
    ).outerjoin(WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id).filter(
        ContractDB.world_id == world.id, ContractDB.federation_id == fed.id, ContractDB.status == "active",
        GameWrestlerDB.is_npc, GameWrestlerDB.is_active, GameWrestlerDB.morale >= HAPPY,
    ).all()
    rows.sort(key=lambda row: (-((row[0].morale or 0) + unless_none(row[1], 50)), row[0].name, row[0].id))
    seen: Dict[str, GameWrestlerDB] = {}
    for wrestler, _loyalty in rows:
        seen.setdefault(wrestler.id, wrestler)
    return list(seen.values())


def view(db: Session, world: WorldDB, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """Where the campaign stands, or None if this world isn't part of one."""
    state = _state(world)
    if state is None:
        return None
    chapter = int(state["chapter"])
    status = ((world.world_config or {}).get(SCENARIO_KEY) or {}).get("status", ACTIVE)
    fed = _own(db, world)
    over = status != ACTIVE and fed is not None
    onward = chapter + 1 if status == WON else chapter
    moving = db.get(WorldDB, state["next_world_id"]) if state.get("next_world_id") else None
    ahead = CHAPTERS[onward - 1] if over and onward <= len(CHAPTERS) else None
    able = ahead is not None and moving is None and world.host_user_id == user_id
    return {
        "chapter": chapter, "chapters": len(CHAPTERS), "status": status, "past": state.get("past") or [],
        "brought": state.get("brought") or {},
        "complete": status == WON and chapter == len(CHAPTERS),
        "next": {"chapter": onward, "title": ahead.title, "pitch": ahead.pitch, "goal": ahead.goal,
                 "weeks": ahead.weeks, "retry": onward == chapter} if ahead else None,
        "can_continue": able,
        "next_world_id": moving.id if moving is not None else None,
        "pick": LOYAL,
        "followers": [{"id": w.id, "name": w.name, "popularity": w.popularity, "morale": w.morale}
                      for w in followers(db, world, fed)[:12]] if able and fed and status == WON else [],
    }


def _packed(db: Session, wrestler: GameWrestlerDB) -> Dict[str, Any]:
    """Everything about a wrestler that isn't tied to the world they're leaving."""
    skip = {"id", "world_id", "created_at", "updated_at", "last_booked_date", "is_injured", "injury", "injury_return_date"}
    looks = {c.key: getattr(wrestler, c.key) for c in GameWrestlerDB.__table__.columns if c.key not in skip}
    traits = {k: v for k, v in (looks.get("personality_traits") or {}).items() if isinstance(v, (str, bool, int, float, list))}
    traits.pop("created_by", None)
    looks.update(personality_traits=traits, career_goals=[], morale=85, condition=100, win_streak=0, ring_rust_days=0,
                 popularity=max(20, (wrestler.popularity or 0) - NEW_CROWD))
    row = db.query(WrestlerStatsDB).filter_by(wrestler_id=wrestler.id).first()
    stats = {c.key: getattr(row, c.key) for c in WrestlerStatsDB.__table__.columns
             if c.key not in {"id", "wrestler_id", "updated_at"}} if row is not None else {}
    deal = db.query(ContractDB).filter_by(wrestler_id=wrestler.id, status="active").order_by(ContractDB.start_date.desc()).first()
    return {"looks": looks, "stats": stats, "salary": float(deal.salary_weekly or 500) if deal else 500.0}


def _unpack(db: Session, world: WorldDB, fed: GameFederationDB, packed: Dict[str, Any]) -> GameWrestlerDB:
    name = packed["looks"]["name"]
    for namesake in db.query(GameWrestlerDB).filter(GameWrestlerDB.world_id == world.id, GameWrestlerDB.name == name):
        namesake.name = f"{name} Jr."[:100]
    wrestler = GameWrestlerDB(world_id=world.id, **packed["looks"])
    db.add(wrestler)
    db.flush()
    db.add(WrestlerStatsDB(wrestler_id=wrestler.id, **packed["stats"]))
    today = datetime.strptime(world.current_game_date, "%Y-%m-%d")
    db.add(ContractDB(
        world_id=world.id, wrestler_id=wrestler.id, federation_id=fed.id, salary_weekly=packed["salary"],
        start_date=world.current_game_date, end_date=(today + timedelta(weeks=DEAL_WEEKS)).strftime("%Y-%m-%d"),
        is_exclusive=True,
    ))
    return wrestler


def _fitted(scenario: Scenario, brought: Dict[str, Any], packed: List[Dict[str, Any]]) -> Scenario:
    """The chapter with what you bring counted in, so it's never won on the first day."""
    prestige = max(scenario.start_prestige, int(brought.get("prestige") or 0))
    budget = scenario.start_budget + float(brought.get("money") or 0)
    target, goal = scenario.target, scenario.goal
    if scenario.kind == "star":
        best = max((int(p["looks"]["popularity"]) for p in packed), default=0)
        if best + 10 > target:
            target = float(min(98, best + 10))
            goal = goal_line("star", target)
    return replace(scenario, start_prestige=min(90, prestige), start_budget=round(budget, 2), target=target, goal=goal)


def go_on(db: Session, world: WorldDB, user_id: str, wrestler_ids: Optional[List[str]] = None) -> PlayerDB:
    """Open the next chapter (or the same one again after a loss) and take your seat in it. Doesn't commit."""
    from game_service import scenario_service, world_service

    now = view(db, world, user_id)
    if now is None:
        raise ValueError("This world isn't part of a campaign.")
    if world.host_user_id != user_id:
        raise ValueError("Only the promoter whose campaign this is can go on.")
    if now["next_world_id"]:
        raise ValueError("The next chapter is already open. It's in your list of worlds.")
    if now["complete"]:
        raise ValueError("That was the last chapter.")
    if now["next"] is None:
        raise ValueError("Finish this chapter first.")
    state, fed = _state(world), _own(db, world)
    assert state is not None and fed is not None
    record = dict((world.world_config or {})[SCENARIO_KEY])
    past = list(state.get("past") or []) + [{
        "chapter": now["chapter"], "title": record["title"], "status": record["status"], "result": record["result"],
    }]
    if now["next"]["retry"]:
        # Try again with exactly what you walked in with
        brought, packed = dict(state.get("brought") or {}), list((world_notes.load(db, world.id, PACKED_KEY) or {}).get("wrestlers") or [])
    else:
        willing = followers(db, world, fed)
        picked = willing[:LOYAL] if wrestler_ids is None else [w for w in willing if w.id in set(wrestler_ids)]
        if wrestler_ids is not None and len(picked) != len(set(wrestler_ids)):
            raise ValueError("Somebody you picked isn't willing to follow you.")
        if len(picked) > LOYAL:
            raise ValueError(f"Up to {LOYAL} wrestlers can come along.")
        packed = [_packed(db, w) for w in picked]
        brought = {
            "prestige": round((fed.prestige or 0) * REPUTATION_KEPT),
            "money": round(min(MONEY_LIMIT, max(0.0, float(fed.budget or 0)) * MONEY_KEPT), 2),
            "wrestlers": [w.name for w in picked],
        }
    chapter = int(now["next"]["chapter"])
    scenario = _fitted(CHAPTERS[chapter - 1], brought, packed)
    fresh = world_service.stage_chapter(
        db, f"{fed.name}: {scenario.title}"[:100], scenario, host_user_id=user_id, start_date=world.current_game_date,
        config={k: v for k, v in (world.world_config or {}).items() if k in SETTINGS_KEPT},
    )
    begin(fresh, chapter, past, brought)
    world_notes.save(db, fresh.id, PACKED_KEY, {"wrestlers": packed})
    player = world_service.stage_player(
        db, user_id, fresh.id, "promoter", federation_name=fed.name, federation_short_name=fed.short_name,
        federation_description=fed.description, home_region=fed.home_region, style=fed.style,
    )
    db.flush()
    scenario_service.attach_player(db, fresh, player)
    new_fed = db.get(GameFederationDB, player.federation_id)
    for wrestler in packed:
        _unpack(db, fresh, new_fed, wrestler)
    if scenario.kind == "prestige_rank":
        top = db.query(GameFederationDB).filter(
            GameFederationDB.world_id == fresh.id, GameFederationDB.id != new_fed.id,
        ).order_by(GameFederationDB.prestige.desc(), GameFederationDB.name).first()
        if top is not None:  # somebody is always ahead of you when the last chapter opens
            top.prestige = max(top.prestige or 0, min(95, (new_fed.prestige or 0) + 15))
    db.flush()
    state["next_world_id"] = fresh.id
    _save(world, state)
    return player
