"""How often somebody may try a password or a sign-up code, and where passwords are checked.

Checking a password is slow on purpose, about a quarter of a second of one
core. So it runs on two threads of its own, and everybody else's pages keep
moving while it does. Only so many can wait in line; past that the server says
it's busy.

A try is counted when it starts and taken back if it was right, so many tries
sent at once count like tries sent one by one. The counts live in memory: the
game is one server process, and a restart clears them.
"""

from __future__ import annotations

import asyncio
import math
import time
from collections import OrderedDict, deque
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Deque, Tuple

from fastapi import HTTPException, Request

MINUTE = 60.0
MAX_WAITING = 40  # password checks in line; about five seconds' worth

_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="passwords")
_waiting = 0


async def off_the_loop(work: Callable[..., Any], *args: Any) -> Any:
    """Run a password check or hash without holding up every other request."""
    global _waiting
    if _waiting >= MAX_WAITING:
        raise HTTPException(status_code=503, detail="The server is busy. Try again in a moment.",
                            headers={"Retry-After": "5"})
    _waiting += 1
    try:
        return await asyncio.get_running_loop().run_in_executor(_pool, work, *args)
    finally:
        _waiting -= 1


class Limit:
    """At most ``allowed`` tries in ``seconds`` for each key."""

    def __init__(self, allowed: int, seconds: float, *, keys: int = 10_000, clock: Callable[[], float] = time.monotonic):
        self.allowed, self.seconds, self.keys, self.clock = allowed, seconds, keys, clock
        self._tries: "OrderedDict[str, Deque[float]]" = OrderedDict()

    def _recent(self, key: str) -> Deque[float]:
        tries = self._tries.get(key) or deque()
        since = self.clock() - self.seconds
        while tries and tries[0] <= since:
            tries.popleft()
        return tries

    def wait(self, key: str) -> float:
        """Seconds until this key may try again; 0 when it may now."""
        tries = self._recent(key)
        return tries[0] + self.seconds - self.clock() if len(tries) >= self.allowed else 0.0

    def count(self, key: str) -> None:
        tries = self._recent(key)
        tries.append(self.clock())
        self._tries[key] = tries
        self._tries.move_to_end(key)
        while len(self._tries) > self.keys:
            self._tries.popitem(last=False)

    def take_back(self, key: str) -> None:
        tries = self._tries.get(key)
        if tries:
            tries.pop()

    def clear(self) -> None:
        self._tries.clear()


class Guard:
    """Several limits on one kind of try. A try has to pass all of them."""

    def __init__(self, *limits: Limit):
        self.limits = limits

    def start(self, *keys: str) -> Tuple[str, ...]:
        """Count a try, one key for each limit, or answer 429 with how long to wait."""
        wait = max(limit.wait(key) for limit, key in zip(self.limits, keys))
        if wait > 0:
            minutes = math.ceil(wait / MINUTE)
            raise HTTPException(
                status_code=429,
                detail=f"Too many tries. Wait {minutes} minute{'' if minutes == 1 else 's'} and try again.",
                headers={"Retry-After": str(math.ceil(wait))},
            )
        for limit, key in zip(self.limits, keys):
            limit.count(key)
        return keys

    async def check(self, keys: Tuple[str, ...], work: Callable[..., bool], *args: Any) -> bool:
        """Run a password check off the loop. Only a wrong password stays counted."""
        wrong = False
        try:
            wrong = not await off_the_loop(work, *args)
        finally:
            if not wrong:
                self.was_right(keys)
        return not wrong

    def was_right(self, keys: Tuple[str, ...]) -> None:
        for limit, key in zip(self.limits, keys):
            limit.take_back(key)

    def clear(self) -> None:
        for limit in self.limits:
            limit.clear()


def address(request: Request) -> str:
    return request.client.host if request.client else "unknown"


# For one name from one address, for one name from anywhere, and for one address.
passwords = Guard(Limit(10, 15 * MINUTE), Limit(50, 15 * MINUTE), Limit(40, 15 * MINUTE))
# For one address, and for the whole server.
signup_codes = Guard(Limit(20, 15 * MINUTE), Limit(200, 60 * MINUTE))
