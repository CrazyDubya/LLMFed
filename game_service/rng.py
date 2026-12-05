"""Per-world random seed, so a world can be replayed.

Every new world gets ``world_config["seed"]``. Creating the world and each
game day run with Python's global ``random`` reseeded from that seed and a
label (``"create"``, ``"tick:<n>"``), and the global state is put back
afterwards. Because each day is seeded from (seed, day number) rather than
from the previous day's state, replaying a world from the same point (for
example after restoring a checkpoint in place) produces the same days.

Limits worth knowing:

* Entity ids are still random UUIDs and a few systems use them (show day
  from a federation id hash, ``ORDER BY id``), so two *separate* worlds made
  from the same seed get the same starting roster but can drift apart once
  ticking. Same world, same point, same seed: same result.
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

SEED_KEY = "seed"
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
def seeded(seed: Optional[int], label: str) -> Iterator[None]:
    """Run the block with ``random`` seeded from (seed, label).

    With ``seed`` None the block runs unchanged. Nested seeded blocks are
    allowed (the lock is re-entrant); each restores what it found.
    """
    if seed is None:
        yield
        return
    with _lock:
        saved = random.getstate()
        random.seed(derive(seed, label))
        try:
            yield
        finally:
            random.setstate(saved)
