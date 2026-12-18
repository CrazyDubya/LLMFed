"""Check that a seeded world is repeatable: fingerprint it, or replay it from day one.

A fingerprint is every world-owned row (``snapshot_service``'s scoping), with
what is meant to differ between two copies of a world left out: the world id,
the namespace of ids minted from the seed (``models.ids``), integer row ids,
timestamps, and the LLM spend ledger (a replay branch reads its replies from
the tape, see ``game_service.llm_tape``, and spends nothing). Two worlds with equal fingerprints played out the same.

``replay_from_day_one`` makes a fresh world from a world's seed, with the LLM
off, runs it for as many days as the original has run, and reports which
tables came out differently. It replays only what the seed decides: a
player's choices and LLM replies in the original aren't replayed, so a world
with either can differ, and the result says so.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from sqlalchemy import DateTime, Integer, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from game_service import llm_policy, rng
from game_service.snapshot_service import _model_classes_by_table, _world_scope
from models import ids
from models.game_models import PlayerDB, WorldDB


def _norm(value: Any, world_id: str) -> Any:
    if isinstance(value, str):
        if value == world_id:
            return "WORLD"
        if ids.is_world_id(value):
            return "ID:" + ids.stable_key(value)
        return value.replace(world_id, "WORLD")
    if isinstance(value, list):
        return [_norm(v, world_id) for v in value]
    if isinstance(value, dict):
        return {_norm(k, world_id): _norm(v, world_id) for k, v in value.items()}
    return value


async def world_fingerprint(db: AsyncSession, world_id: str) -> Dict[str, List[str]]:
    """One sorted list of normalised rows per world-owned table, plus the world's clock."""
    world = await db.get(WorldDB, world_id)
    if world is None:
        raise ValueError(f"World '{world_id}' not found")
    out: Dict[str, List[str]] = {
        "worlds": [json.dumps({"date": str(world.current_game_date), "tick": world.current_tick})],
    }
    for name, model_cls in _model_classes_by_table().items():
        if model_cls is WorldDB:
            continue
        table = model_cls.__table__
        columns = [
            c for c in table.c
            if not isinstance(c.type, DateTime)
            and not (c.primary_key and isinstance(c.type, Integer))
        ]
        rows = (await db.execute(
            table.select().with_only_columns(*columns).where(_world_scope(table, world_id))
        )).mappings()
        out[name] = sorted(
            json.dumps(_norm(dict(r), world_id), sort_keys=True, default=str) for r in rows
            if not (name == "world_state" and r.get("key") == llm_policy.USAGE_KEY)
        )
    return out


def differing_tables(a: Dict[str, List[str]], b: Dict[str, List[str]]) -> List[str]:
    return sorted(k for k in a.keys() | b.keys() if a.get(k) != b.get(k))


async def replay_from_day_one(db: AsyncSession, world_id: str, days: Optional[int] = None) -> Dict[str, Any]:
    """Make a fresh copy of a world from its seed and run it ``days`` days
    (default: as many as the original has run). The copy is left inactive so
    the scheduler doesn't tick it."""
    from game_service.world_service import create_world
    from game_service.world_ticker import WorldTicker

    original = await db.get(WorldDB, world_id)
    if original is None:
        raise ValueError(f"World '{world_id}' not found")
    seed = rng.world_seed(original)
    if seed is None:
        raise ValueError("This world was made before worlds had seeds, so it can't be replayed")
    run_days = (original.current_tick or 0) if days is None else days
    if run_days < 0:
        raise ValueError("days can't be negative")

    replay = await create_world(
        db, f"{original.name} (replay)"[:100], original.description,
        world_config={rng.SEED_KEY: seed, "llm": {"mode": "off"}},
    )
    if run_days:
        await WorldTicker(db, replay.id).tick(run_days)
    replay.is_active = False
    await db.commit()

    notes = []
    if (await db.scalar(select(func.count()).select_from(PlayerDB).where(PlayerDB.world_id == world_id)) or 0):
        notes.append("The original has players; their choices aren't replayed.")
    if llm_policy.get_settings(original).get("mode", "off") != "off":
        notes.append("The original has the LLM on; its replies aren't replayed.")

    compared = run_days == (original.current_tick or 0)
    differences = (
        differing_tables(await world_fingerprint(db, world_id), await world_fingerprint(db, replay.id))
        if compared else []
    )
    if not compared:
        notes.append(f"Ran {run_days} days, the original has run {original.current_tick or 0}, so nothing was compared.")
    return {
        "world_id": world_id,
        "replay_world_id": replay.id,
        "seed": seed,
        "days": run_days,
        "compared": compared,
        "matches": compared and not differences,
        "differences": differences,
        "notes": notes,
    }
