"""The sandbox switch: change a solo world by hand, at the price of its trophies.

Once a world's owner switches it on, they can set any promotion's money and
prestige, and any wrestler's skills, popularity, morale, condition, injury and
contract end. It can't be switched off again: from that day the world is
marked as a sandbox, and it shows no achievements and gives out no season
trophies. Only in a world nobody else plays in, and not while a scenario is
still being played.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from game_service import injuries
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, WorldDB, WrestlerStatsDB

CONFIG_KEY = "sandbox"
STATS = ("power", "speed", "technical", "aerial", "brawling", "submission", "stamina", "toughness", "charisma", "mic_skill",
         "psychology", "selling")
FEELINGS = ("popularity", "morale", "condition")


class SandboxError(ValueError):
    """Can't be done; the text says why."""


def since(world: Optional[WorldDB]) -> Optional[str]:
    """The day the world became a sandbox, or None."""
    value = (world.world_config or {}).get(CONFIG_KEY) if world is not None else None
    return value.get("since") if isinstance(value, dict) else None


def why_not(world: WorldDB, user_id: str) -> Optional[str]:
    if world.host_user_id != user_id:
        return "Only the person who made this world can do that."
    if world.is_multiplayer or (world.max_players or 1) > 1:
        return "Other people can play in this world, so it can't be a sandbox."
    if ((world.world_config or {}).get("scenario") or {}).get("status") == "active":
        return "This world has a goal to reach. Finish the scenario first."
    return None


def switch_on(world: WorldDB, user_id: str) -> None:
    if since(world):
        raise SandboxError("This world is a sandbox already.")
    no = why_not(world, user_id)
    if no:
        raise SandboxError(no)
    world.world_config = {**(world.world_config or {}), CONFIG_KEY: {"since": world.current_game_date}}


def check(world: WorldDB, user_id: str) -> None:
    if not since(world):
        raise SandboxError("Switch the sandbox on first.")
    no = why_not(world, user_id)
    if no:
        raise SandboxError(no)


def set_promotion(world: WorldDB, fed: GameFederationDB, changes: Dict[str, Any]) -> None:
    if changes.get("budget") is not None:
        fed.budget = float(changes["budget"])
    if changes.get("prestige") is not None:
        fed.prestige = int(changes["prestige"])


def set_wrestler(db: Session, world: WorldDB, w: GameWrestlerDB, changes: Dict[str, Any]) -> None:
    for name in FEELINGS:
        if changes.get(name) is not None:
            setattr(w, name, int(changes[name]))
    stats = db.query(WrestlerStatsDB).filter_by(wrestler_id=w.id).first()
    for name, value in (changes.get("stats") or {}).items():
        if name not in STATS:
            raise SandboxError(f"There's no skill called {name}.")
        if stats is not None:
            setattr(stats, name, int(value))
    weeks = changes.get("injured_weeks")
    if weeks == 0:
        w.is_injured, w.injury, w.injury_return_date = False, None, None
    elif weeks is not None:
        injuries.injure(w, world.current_game_date, int(weeks), cause="sandbox")
    if changes.get("contract_ends") is not None:
        ends = date.fromisoformat(changes["contract_ends"]).isoformat()
        if ends <= (world.current_game_date or ""):
            raise SandboxError("A contract has to end after today.")
        deal = db.query(ContractDB).filter_by(wrestler_id=w.id, status="active").order_by(ContractDB.start_date.desc()).first()
        if deal is None:
            raise SandboxError(f"{w.name} has no contract.")
        deal.end_date = ends
    db.flush()


def view(db: Session, world: WorldDB, user_id: str) -> Dict[str, Any]:
    """Whether it's on, whether it could be, and what there is to change."""
    on = since(world)
    out: Dict[str, Any] = {"since": on, "why_not": why_not(world, user_id), "stats": list(STATS), "promotions": [], "wrestlers": []}
    if not on:
        return out
    ends = {wid: day for wid, day in db.query(ContractDB.wrestler_id, ContractDB.end_date).filter(
        ContractDB.world_id == world.id, ContractDB.status == "active").order_by(ContractDB.start_date)}
    out["promotions"] = [{"id": f.id, "name": f.name, "budget": round(f.budget or 0, 2), "prestige": f.prestige} for f in db.query(
        GameFederationDB).filter(GameFederationDB.world_id == world.id, GameFederationDB.is_active.is_(True)).order_by(GameFederationDB.name)]
    out["wrestlers"] = [{
        "id": w.id, "name": w.name, **{k: getattr(w, k) for k in FEELINGS}, "injured": bool(w.is_injured),
        "contract_ends": ends.get(w.id), "stats": {k: getattr(s, k) for k in STATS},
    } for w, s in db.query(GameWrestlerDB, WrestlerStatsDB).join(WrestlerStatsDB, WrestlerStatsDB.wrestler_id == GameWrestlerDB.id).filter(
        GameWrestlerDB.world_id == world.id, GameWrestlerDB.is_active.is_(True)).order_by(GameWrestlerDB.name)]
    return out
