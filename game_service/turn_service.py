"""Who advances the day in a shared world.

A single-player world advances whenever its player says so. In a multiplayer
world the host decides, in one of two modes (``world_config["tick_mode"]``):

- ``host``: only the host advances the day (and pauses or resumes the
  auto-ticker for it).
- ``ready``: each player marks themselves ready, with how many days they're
  happy to move on. When everyone is ready the world advances by the fewest
  days anyone asked for. The host can still advance it without waiting, and
  the auto-ticker leaves the world alone.

Readiness is kept per tick in world state, so it lapses as soon as the world
moves on, however it moved.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from game_service import invite_service
from models.core_models import PlayerDB, WorldDB, WorldStateDB
from sqlalchemy import select

MODE_KEY = "tick_mode"
HOST, READY = "host", "ready"
MODES = (HOST, READY)
STATE_KEY = "ready_check"


def tick_mode(world: WorldDB) -> str:
    mode = (world.world_config or {}).get(MODE_KEY)
    return mode if mode in MODES else HOST


def set_tick_mode(world: WorldDB, mode: str) -> None:
    if mode not in MODES:
        raise ValueError(f"tick_mode must be one of {', '.join(MODES)}")
    world.world_config = {**(world.world_config or {}), MODE_KEY: mode}


def is_shared(world: WorldDB) -> bool:
    return bool(world.is_multiplayer)


def may_advance(world: WorldDB, user_id: str, is_admin: bool = False) -> bool:
    """Whether this world player may advance the day directly."""
    return is_admin or not is_shared(world) or invite_service.is_host(world, user_id)


def voters(db: Session, world_id: str) -> list[PlayerDB]:
    """The players whose readiness counts."""
    return list(db.scalars(select(PlayerDB).where(PlayerDB.world_id == world_id, PlayerDB.is_active).order_by(PlayerDB.created_at, PlayerDB.id)).all())


def _state_row(db: Session, world_id: str) -> WorldStateDB | None:
    return db.scalars(select(WorldStateDB).filter_by(world_id=world_id, key=STATE_KEY)).first()


def ready_players(db: Session, world: WorldDB) -> dict[str, int]:
    """player_id -> days, for this tick only."""
    row = _state_row(db, world.id)
    value = row.value if row is not None else None
    if not isinstance(value, dict) or value.get("tick") != world.current_tick:
        return {}
    return {str(k): int(v) for k, v in (value.get("ready") or {}).items()}


def _save(db: Session, world: WorldDB, ready: dict[str, int]) -> None:
    value = {"tick": world.current_tick, "ready": ready}
    row = _state_row(db, world.id)
    if row is None:
        db.add(WorldStateDB(world_id=world.id, key=STATE_KEY, value=value))
    else:
        row.value = value


def mark_ready(db: Session, world: WorldDB, player: PlayerDB, days: int) -> int | None:
    """Record the player as ready. Returns the days to advance if everyone now is."""
    if tick_mode(world) != READY or not is_shared(world):
        raise ValueError("This world doesn't use a ready check; its host advances the day.")
    if not 1 <= days <= 30:
        raise ValueError("days must be 1-30")
    ready = ready_players(db, world)
    ready[player.id] = days
    _save(db, world, ready)
    everyone = [p.id for p in voters(db, world.id)]
    if everyone and all(pid in ready for pid in everyone):
        return min(ready[pid] for pid in everyone)
    return None


def unmark_ready(db: Session, world: WorldDB, player: PlayerDB) -> None:
    ready = ready_players(db, world)
    if ready.pop(player.id, None) is not None:
        _save(db, world, ready)


def _label(player: PlayerDB) -> str:
    if player.federation is not None:
        return player.federation.name
    if player.wrestler is not None:
        return player.wrestler.name
    return "A player"


def status(db: Session, world: WorldDB, viewer: PlayerDB | None, is_admin: bool = False) -> dict[str, Any]:
    from game_service import league_clock

    ready = ready_players(db, world) if tick_mode(world) == READY else {}
    players = voters(db, world.id)
    return {
        "league_clock": league_clock.status(world) if is_shared(world) else None,
        "world_id": world.id,
        "shared": is_shared(world),
        "tick_mode": tick_mode(world),
        "current_tick": world.current_tick,
        "current_game_date": world.current_game_date,
        "is_host": viewer is not None and invite_service.is_host(world, viewer.user_id),
        "can_advance": viewer is not None and may_advance(world, viewer.user_id, is_admin),
        "you_are_ready": viewer is not None and viewer.id in ready,
        "players": [
            {
                "name": _label(p),
                "player_type": p.player_type,
                "is_host": invite_service.is_host(world, p.user_id),
                "ready": p.id in ready,
                "days": ready.get(p.id),
                "is_you": viewer is not None and p.id == viewer.id,
            }
            for p in players
        ],
    }
