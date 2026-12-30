"""Background check for league clock deadlines.

Runs inside the API process from startup. Every ``LLMFED_LEAGUE_CLOCK_POLL``
seconds (default 60) it moves on each shared world whose league clock
deadline has passed, then tells connected players the day moved. It touches
no world without the clock on, so it is separate from the admin auto-ticker,
which advances every world. Set ``LLMFED_LEAGUE_CLOCK=off`` to stop it.
"""

from __future__ import annotations

import logging

from game_service.background_worker import (
    PollingWorker,
    env_flag_enabled,
    env_poll_seconds,
    run_world_ticks_and_publish,
    startup_workers,
)

logger = logging.getLogger(__name__)


def _check_once() -> dict:
    from agent_service.database import SessionLocal
    from game_service import league_clock

    with SessionLocal() as db:
        return league_clock.run_due(db)


async def _step() -> None:
    await run_world_ticks_and_publish(_check_once)


worker = startup_workers.register(
    PollingWorker(
        name="league_clock_watcher",
        step=_step,
        interval=lambda: env_poll_seconds("LLMFED_LEAGUE_CLOCK_POLL"),
        sleep_first=True,
        enabled_check=lambda: env_flag_enabled("LLMFED_LEAGUE_CLOCK"),
        on_error=lambda _exc: logger.warning("League clock check failed", exc_info=True),
    )
)


def _poll_seconds() -> float:
    return worker.poll_seconds()


def enabled() -> bool:
    return worker.enabled()


def start() -> None:
    worker.start()


async def stop() -> None:
    await worker.stop()
