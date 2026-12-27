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
import os
from typing import Optional

logger = logging.getLogger(__name__)

_task: Optional[asyncio.Task] = None


def _poll_seconds() -> float:
    try:
        return max(10.0, float(os.getenv("LLMFED_NOTIFY_POLL", "60")))
    except ValueError:
        return 60.0


def enabled() -> bool:
    return os.getenv("LLMFED_NOTIFY", "on").lower() not in ("0", "off", "false", "no")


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


async def _loop() -> None:
    loop = asyncio.get_running_loop()
    while True:
        try:
            await asyncio.sleep(_poll_seconds())
            await loop.run_in_executor(None, run_once)
        except asyncio.CancelledError:
            break
        except Exception:
            logger.warning("Alert step failed", exc_info=True)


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
