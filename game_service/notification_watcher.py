"""Background step for alerts: league clock reminders and browser push.

Runs inside the API process from startup. Every ``LLMFED_NOTIFY_POLL``
seconds (default 60) it writes league clock reminders that are due, then
sends browser push for new alerts and posts to the chat channels hosts have
connected. Set ``LLMFED_NOTIFY=off`` to stop it; the
bell inbox still fills from game events either way.
"""

from __future__ import annotations

import asyncio
import logging

from game_service.background_worker import (
    PollingWorker,
    env_flag_enabled,
    env_poll_seconds,
    startup_workers,
)

logger = logging.getLogger(__name__)


def run_once() -> dict:
    from agent_service.database import SessionLocal
    from game_service import chat_channel_service, notification_service

    with SessionLocal() as db:
        reminders = notification_service.deadline_reminders(db)
        db.commit()
        pushed = notification_service.deliver_pending(db)
        db.commit()
        chats = chat_channel_service.deliver_pending(db)
        db.commit()
    return {"reminders": reminders, **pushed, "chats": chats}


async def _step() -> None:
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, run_once)


worker = startup_workers.register(
    PollingWorker(
        name="notification_watcher",
        step=_step,
        interval=lambda: env_poll_seconds("LLMFED_NOTIFY_POLL"),
        sleep_first=True,
        enabled_check=lambda: env_flag_enabled("LLMFED_NOTIFY"),
        on_error=lambda _exc: logger.warning("Alert step failed", exc_info=True),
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
