"""Content packs: a world with your own names, towns, buildings, networks, sponsors and celebrities.

A pack is a small file loaded when a world is made. It is checked, trimmed to the parts the game
knows and kept in the world's settings, so it goes with the world into checkpoints and branches.
Whatever a pack leaves out comes from the game's own lists. A world without a pack is untouched.

Everything here answers for a world: "which networks", "which buildings". The lists the game
ships with stay where they are used, and are passed in as the fallback.
"""
from __future__ import annotations

import random
import re
from typing import Any, Dict, List, Optional, Sequence

from pydantic import ValidationError

from core_engine.crowd import home_region
from models.content_pack_schemas import ContentPack

CONFIG_KEY = "content_pack"


def adopt(config: Dict[str, Any]) -> Dict[str, Any]:
    """A new world's settings with its pack checked. Raises ValueError with the first thing wrong."""
    raw = config.pop(CONFIG_KEY, None)
    if raw is None:
        return config
    try:
        pack = ContentPack.model_validate(raw)
    except ValidationError as e:
        first = e.errors()[0]
        where = ", ".join(str(p) for p in first["loc"] if not isinstance(p, int))
        raise ValueError(f"That content pack can't be used. {where or 'The file'}: {first['msg'].removeprefix('Value error, ')}") from e
    return {**config, CONFIG_KEY: pack.model_dump(exclude_defaults=True)}


def of(world: Any) -> Dict[str, Any]:
    return (getattr(world, "world_config", None) or {}).get(CONFIG_KEY) or {}


def buildings(world: Any, region: str, tier: str, fallback: Sequence[str]) -> List[str]:
    """The pack's buildings of that size in that region, or the game's own."""
    return [b["name"] for b in of(world).get("buildings", []) if b["size"] == tier and home_region(b["town"]) == region] or list(fallback)


def networks(world: Any, fallback: Sequence[str]) -> List[str]:
    return of(world).get("networks") or list(fallback)


def sponsors(world: Any, fallback: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The pack's sponsors, each on the usual terms for its kind."""
    out: List[Dict[str, Any]] = []
    for s in of(world).get("sponsors", []):
        usual = [f for f in fallback if f["kind"] == s["kind"]]
        out.append({**usual[len(out) % len(usual)], "name": s["name"]})
    return out or list(fallback)


def celebrities(world: Any, fallback: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """The pack's celebrities by key, priced by how famous they are."""
    fees = {5: 57_000, 4: 32_000, 3: 17_000, 2: 7_000, 1: 3_000}
    return {f"pack_{re.sub(r'[^a-z0-9]+', '_', c['name'].lower()).strip('_')}"[:40]: {
        "name": c["name"], "known_for": c["known_for"], "fame": c["fame"], "fee": fees[c["fame"]], "athlete": c.get("athlete", False),
        "risk": 0.05 if c.get("athlete") else 0.12} for c in of(world).get("celebrities", [])} or fallback


def names(world: Any) -> Optional[Dict[str, List[str]]]:
    return of(world).get("names")


def hometown(world: Any, wrestler_name: str) -> Optional[str]:
    """Where a new wrestler is from, on its own dice. None without a pack that lists towns."""
    towns = of(world).get("towns")
    return random.Random(f"hometown:{wrestler_name}").choice(towns) if towns else None
