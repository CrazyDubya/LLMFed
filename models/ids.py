"""
Entity ids.

Outside a seeded world step, ids are random UUIDv4 strings, as before.

Inside one (world creation and each game day of a seeded world, see
``game_service.rng``), ids are UUIDv8 strings built from two parts:

* the first 32 bits are the world's namespace, taken from a hash of the
  world's own id, so two worlds never mint the same id;
* the rest comes from a generator seeded from the world's seed and the step,
  so two worlds made from the same seed mint ids in the same order and
  sort the same way.

``stable_key`` gives the part of an id that doesn't depend on which world it
is in, for code that hashes an id (a federation's show day).
"""

from __future__ import annotations

import contextvars
import hashlib
import random
import uuid
from contextlib import contextmanager
from typing import Iterator, Optional, Tuple

__all__ = ["new_id", "id_stream", "namespace_for", "stable_key", "is_world_id"]

_stream: contextvars.ContextVar[Optional[Tuple[int, random.Random]]] = contextvars.ContextVar(
    "llmfed_id_stream", default=None,
)

_VERSION = 8
_VARIANT = 0b10


def namespace_for(world_id: str) -> int:
    """The 32-bit namespace of a world's ids."""
    return int.from_bytes(hashlib.sha256(world_id.encode("utf-8")).digest()[:4], "big")


def _format(namespace: int, bits: int) -> str:
    # 128 bits: 32 namespace | 16 | 4 version | 12 | 2 variant | 62
    a = (bits >> 74) & 0xFFFF
    b = (bits >> 62) & 0xFFF
    c = bits & ((1 << 62) - 1)
    value = (namespace << 96) | (a << 80) | (_VERSION << 76) | (b << 64) | (_VARIANT << 62) | c
    return str(uuid.UUID(int=value))


def new_id() -> str:
    """A new entity id: deterministic inside a seeded world step, random otherwise."""
    current = _stream.get()
    if current is None:
        return str(uuid.uuid4())
    namespace, generator = current
    return _format(namespace, generator.getrandbits(90))


@contextmanager
def id_stream(world_id: str, seed: int) -> Iterator[None]:
    """Mint ids for ``world_id`` from ``seed`` for the length of the block."""
    token = _stream.set((namespace_for(world_id), random.Random(seed)))
    try:
        yield
    finally:
        _stream.reset(token)


def is_world_id(value: str) -> bool:
    """True for an id minted by a seeded world step."""
    try:
        return uuid.UUID(value).version == _VERSION
    except (ValueError, AttributeError, TypeError):
        return False


def stable_key(value: str) -> str:
    """``value`` without its world namespace, if it has one; otherwise ``value`` itself."""
    return value[9:] if is_world_id(value) else value


def rebase(value: str, world_id: str) -> str:
    """The same id in another world's namespace (for a branch that replays)."""
    if not is_world_id(value):
        return value
    namespace = namespace_for(world_id)
    return f"{namespace:08x}" + value[8:]
