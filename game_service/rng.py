"""Per-world random seed, so a world can be replayed.

Every new world gets ``world_config["seed"]``. Creating the world and each
game day run with Python's global ``random`` reseeded from that seed and a
label (``"create"``, ``"tick:<n>"``), and the global state is put back
afterwards. Because each day is seeded from (seed, day number) rather than
from the previous day's state, replaying a world from the same point (for
example after restoring a checkpoint in place) produces the same days.

Limits worth knowing:

* Entity ids made while a seeded step runs are minted from the seed too
  (``models.ids``), in the world's own namespace, so two separate worlds made
  from the same seed sort their rows the same way and play out the same.
  Ids made outside a step (a player's request between days) are random.
* With the LLM on, replies are not repeatable, so neither is the world.
* The reseed is process-wide and guarded by a lock, so seeded days of
  different worlds run one at a time. Code outside a seeded block that draws
  from ``random`` while a day runs (another request on another thread) still
  shares the stream; in tests, benchmarks and the CLI nothing does.
* Worlds created before this change have no seed and behave exactly as
  before.
"""

from __future__ import annotations

import hashlib
import random
import threading
from contextlib import contextmanager
from typing import Any, Iterator, Optional

from models import ids

SEED_KEY = "seed"
# Largest seed a player can type: what a browser can hold as an exact number.
MAX_SEED = 2**53 - 1
_SEED_BITS = 48
_lock = threading.RLock()


def new_seed() -> int:
    """A fresh seed. Drawn from the global ``random`` so a test that seeds
    ``random`` before creating a world still gets a repeatable world."""
    return random.getrandbits(_SEED_BITS)


def normalize_seed(value: Any) -> Optional[int]:
    """An int seed from user input, or None if it isn't one."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().lstrip("-").isdigit():
        return int(value.strip())
    return None


def world_seed(world) -> Optional[int]:
    config = getattr(world, "world_config", None) or {}
    return normalize_seed(config.get(SEED_KEY))


def derive(seed: int, label: str) -> int:
    """A stable 64-bit seed for one labelled step of a seeded world."""
    digest = hashlib.sha256(f"{seed}:{label}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


@contextmanager
def seeded(seed: Optional[int], label: str, world_id: Optional[str] = None) -> Iterator[None]:
    """Run the block with ``random`` seeded from (seed, label).

    With ``world_id``, new entity ids in the block are minted from
    (seed, label) too, in that world's namespace (see ``models.ids``); ids
    come from their own generator, so they don't change what ``random``
    draws. With ``seed`` None the block runs unchanged. Nested seeded blocks
    are allowed (the lock is re-entrant); each restores what it found.
    """
    if seed is None:
        yield
        return
    with _lock:
        saved = random.getstate()
        random.seed(derive(seed, label))
        try:
            if world_id is None:
                yield
            else:
                with ids.id_stream(world_id, derive(seed, f"{label}:ids")):
                    yield
        finally:
            random.setstate(saved)


def roll(world: Any, label: str) -> float:
    """Draw a float in [0.0, 1.0) inside the world's seeded RNG context."""
    with seeded(world_seed(world), label, getattr(world, "id", None)):
        return random.random()


def isolated_roll(
    world: Any,
    label: str,
    *,
    unseeded_fallback: str = "global",
) -> float:
    """Draw a float in [0.0, 1.0) from a local ``random.Random`` stream.

    Unlike :func:`roll`, a seeded draw never touches Python's global ``random``
    state. When ``world`` has no seed:

    * ``unseeded_fallback="global"`` draws from Python's global ``random.random()``.
    * ``unseeded_fallback="derive"`` derives a local stream from seed ``0`` and
      ``f"{label}:{world.id}"`` (or ``f"{label}:"`` when ``world`` is ``None``),
      leaving global ``random`` untouched while keeping unseeded worlds distinct.
    """
    seed = world_seed(world) if world is not None else None
    if seed is None:
        if unseeded_fallback == "derive":
            world_id = getattr(world, "id", "") if world is not None else ""
            return random.Random(derive(0, f"{label}:{world_id}")).random()
        if unseeded_fallback == "global":
            return random.random()
        raise ValueError(f"Unknown unseeded_fallback: {unseeded_fallback!r}")
    return random.Random(derive(seed, label)).random()

