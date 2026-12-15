"""Background check for league clock deadlines.

Runs inside the API process from startup. Every ``LLMFED_LEAGUE_CLOCK_POLL``
seconds (default 60) it moves on each shared world whose league clock
deadline has passed, then tells connected players the day moved. It touches
no world without the clock on, so it is separate from the admin auto-ticker,
which advances every world. Set ``LLMFED_LEAGUE_CLOCK=off`` to stop it.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Optional

logger = logging.getLogger(__name__)

_task: Optional[asyncio.Task] = None


def _poll_seconds() -> float:
    try:
        return max(10.0, float(os.getenv("LLMFED_LEAGUE_CLOCK_POLL", "60")))
    except ValueError:
        return 60.0


def enabled() -> bool:
    return os.getenv("LLMFED_LEAGUE_CLOCK", "on").lower() not in ("0", "off", "false", "no")


def _check_once() -> dict:
    from agent_service.database import SessionLocal
    from game_service import league_clock

    with SessionLocal() as db:
        return league_clock.run_due(db)


async def _loop() -> None:
    from api_gateway import websocket_hub

    loop = asyncio.get_running_loop()
    while True:
        try:
            await asyncio.sleep(_poll_seconds())
            results = await loop.run_in_executor(None, _check_once)
            for world_id, result in results.items():
                await websocket_hub.publish_tick(world_id, result, auto=True)
        except asyncio.CancelledError:
            break
        except Exception:
            logger.warning("League clock check failed", exc_info=True)


def start() -> None:
    global _task
    if not enabled() or (_task is not None and not _task.done()):
        return
    _task = asyncio.get_running_loop().create_task(_loop())


async def stop() -> None:
    global _task
    if _task is not None and not _task.done():
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
    _task = None
