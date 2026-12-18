"""LLM tape: exact replays with AI storytelling on.

Each game day of a seeded world records what the LLM decided that day: every
reply (by feature and prompt) and every yes or no the daily budget gave. A
branch opened with the same seed, or a world rewound in place, reads that
record back when it plays the same day again, so with the same choices the
day goes exactly as it did, and the replies it reads cost nothing. A branch
with another seed has its own record and calls the model fresh.

Only calls made inside a seeded game day are taped (see
``WorldTicker._tick_one_day``); a call a player starts between days, such as a
backstage talk, always runs fresh.

Records are keyed by (world, seed, tick, slot, occurrence). A slot is either
``allow:<feature>`` (the budget's answer) or a hash of the feature and the
prompt, with world ids written without their world namespace so a branch's
prompt matches its parent's. ``occurrence`` counts repeats of a slot within the
day. A world reads its own record first, then each world it branched from,
nearest first.

The tape is not part of a checkpoint. A world keeps only the days a
checkpoint could replay: after each tick, rows at or before its oldest
checkpoint's day (or every row, with no checkpoint) are dropped.
"""

from __future__ import annotations

import contextvars
import hashlib
import json
import re
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterator, List, Optional, Tuple

from sqlalchemy import func, delete, select

from models import ids
from models.tape_models import LLMTapeDB

ALLOW_PREFIX = "allow:"
_YES, _NO = "yes", "no"
_MISSING = object()
_UUID = re.compile(r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}")


@dataclass
class _Day:
    db: object
    world_id: str
    seed: int
    tick: int
    recorded: Dict[Tuple[str, int], Optional[str]]
    counts: Dict[str, int] = field(default_factory=dict)

    def next_slot(self, key: str) -> Tuple[str, int]:
        n = self.counts.get(key, 0)
        self.counts[key] = n + 1
        return key, n

    def record(self, slot: Tuple[str, int], feature: str, content: Optional[str]) -> None:
        key, n = slot
        self.db.add(LLMTapeDB(
            world_id=self.world_id, seed=self.seed, tick=self.tick,
            feature=feature[:40], prompt_key=key, occurrence=n, content=content,
        ))


_day: contextvars.ContextVar[Optional[_Day]] = contextvars.ContextVar("llmfed_llm_tape_day", default=None)


def chain(world) -> List[str]:
    """The worlds whose record ``world`` reads: itself, then its parents, nearest first."""
    lineage = (getattr(world, "world_config", None) or {}).get("lineage")
    path = lineage.get("path") if isinstance(lineage, dict) else None
    worlds = [world.id]
    for step in reversed(path or []):
        wid = step.get("world_id") if isinstance(step, dict) else None
        if wid and wid not in worlds:
            worlds.append(wid)
    return worlds


async def _load(db, worlds: List[str], seed: int, tick: int) -> Dict[Tuple[str, int], Optional[str]]:
    rank = {wid: i for i, wid in enumerate(worlds)}
    best: Dict[Tuple[str, int], Tuple[int, Optional[str]]] = {}
    rows = (await db.execute(
        select(
            LLMTapeDB.world_id, LLMTapeDB.prompt_key, LLMTapeDB.occurrence, LLMTapeDB.content,
        ).where(
            LLMTapeDB.world_id.in_(worlds), LLMTapeDB.seed == seed, LLMTapeDB.tick == tick,
        )
    )).all()
    for wid, key, n, content in rows:
        slot = (key, n)
        if slot not in best or rank[wid] < best[slot][0]:
            best[slot] = (rank[wid], content)
    return {slot: content for slot, (_, content) in best.items()}


@asynccontextmanager
async def day(db, world, seed: Optional[int], tick: int) -> Iterator[None]:
    """Tape the LLM's part of one game day. Does nothing for an unseeded world."""
    if seed is None:
        yield
        return
    state = _Day(db=db, world_id=world.id, seed=seed, tick=tick,
                 recorded=await _load(db, chain(world), seed, tick))
    token = _day.set(state)
    try:
        yield
    finally:
        _day.reset(token)


def _normalize(text: str, world_id: str) -> str:
    def swap(match: re.Match) -> str:
        value = match.group(0)
        if value == world_id:
            return "WORLD"
        return "ID:" + ids.stable_key(value) if ids.is_world_id(value) else value
    return _UUID.sub(swap, text or "")


def prompt_key(feature: str, system: Optional[str], user: str, world_id: str) -> str:
    """The slot for one prompt: the same in a world and its replay branches."""
    payload = json.dumps([feature, _normalize(system or "", world_id), _normalize(user, world_id)])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def allow(feature: str, within_budget: Callable[[], bool]) -> bool:
    """The budget's answer for ``feature``: as recorded, or asked now and recorded."""
    state = _day.get()
    if state is None:
        return within_budget()
    slot = state.next_slot(ALLOW_PREFIX + feature)
    found = state.recorded.get(slot, _MISSING)
    if found is not _MISSING:
        return found == _YES
    ok = within_budget()
    state.record(slot, feature, _YES if ok else _NO)
    return ok


def reply(feature: str, system: Optional[str], user: str, call: Callable[[], Optional[str]],
          within_budget: Callable[[], bool]) -> Optional[str]:
    """The LLM's reply to a prompt: as recorded, or from ``call`` and recorded.

    ``call`` returns the usable reply text, or None when the caller should use
    its template. A recorded None replays as None. On a fresh call the budget
    is checked again, since a recorded yes may come from a day that spent less.
    """
    state = _day.get()
    if state is None:
        return call()
    slot = state.next_slot(prompt_key(feature, system, user, state.world_id))
    found = state.recorded.get(slot, _MISSING)
    if found is not _MISSING:
        return found
    content = call() if within_budget() else None
    state.record(slot, feature, content)
    return content


async def prune(db, world) -> int:
    """Drop the rows of ``world``'s record that no checkpoint can replay. Returns how many."""
    from models.core_models import SnapshotDB

    oldest = await db.scalar(select(func.min(SnapshotDB.tick)).where(SnapshotDB.world_id == world.id))
    floor = oldest if oldest is not None else (world.current_tick or 0)
    return (await db.execute(delete(LLMTapeDB).where(LLMTapeDB.world_id == world.id, LLMTapeDB.tick <= floor).execution_options(synchronize_session=False))).rowcount


async def size(db, world_id: str) -> Dict[str, int]:
    """How much of the record ``world_id`` keeps: replies, budget answers and bytes of text."""
    rows, chars = (await db.execute(select(func.count(LLMTapeDB.id), func.coalesce(func.sum(func.length(LLMTapeDB.content)), 0)).where(LLMTapeDB.world_id == world_id, ~LLMTapeDB.prompt_key.startswith(ALLOW_PREFIX)))).one()
    days = await db.scalar(select(func.count(func.distinct(LLMTapeDB.tick))).where(LLMTapeDB.world_id == world_id))
    return {"replies": int(rows or 0), "days": int(days or 0), "text_bytes": int(chars or 0)}
