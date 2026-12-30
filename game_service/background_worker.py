"""Shared background polling worker primitive and startup worker registry.

Provides one consistent lifecycle for periodic background loops running inside
the FastAPI process:
- ``PollingWorker`` manages ``asyncio.Task`` creation, idempotent start,
  graceful cancellation on ``stop()``, interval floor enforcement, optional
  env-var enable checks, and customizable error handling.
- ``run_world_ticks_and_publish`` executes synchronous world-tick work in the
  default executor and publishes results over ``websocket_hub.publish_tick``.
- ``WorkerRegistry`` starts and stops registered startup watchers together
  during FastAPI lifespan.
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Awaitable, Callable, Dict, Optional, Union

logger = logging.getLogger(__name__)

MIN_POLL_SECONDS: float = 10.0
DEFAULT_POLL_SECONDS: float = 60.0
DISABLED_ENV_VALUES = ("0", "off", "false", "no")

IntervalSpec = Union[float, Callable[[], float]]


def clamp_interval(seconds: float, minimum: float = MIN_POLL_SECONDS) -> float:
    """Enforce the minimum polling interval floor."""
    return max(minimum, float(seconds))


def env_flag_enabled(env_var: str, default: str = "on") -> bool:
    """Return True unless the environment flag is explicitly switched off."""
    return os.getenv(env_var, default).lower() not in DISABLED_ENV_VALUES


def env_poll_seconds(
    env_var: str,
    default: float = DEFAULT_POLL_SECONDS,
    minimum: float = MIN_POLL_SECONDS,
) -> float:
    """Parse a polling interval from an env var with default and floor."""
    try:
        return clamp_interval(float(os.getenv(env_var, str(default))), minimum=minimum)
    except ValueError:
        return clamp_interval(default, minimum=minimum)


async def run_world_ticks_and_publish(
    sync_fn: Callable[[], Dict[str, dict]],
) -> Dict[str, dict]:
    """Run synchronous world-tick work in an executor and broadcast results."""
    from api_gateway import websocket_hub

    loop = asyncio.get_running_loop()
    results = await loop.run_in_executor(None, sync_fn)
    for world_id, result in results.items():
        await websocket_hub.publish_tick(world_id, result, auto=True)
    return results


class PollingWorker:
    """Configurable asyncio polling worker with shared task lifecycle."""

    def __init__(
        self,
        name: str,
        step: Callable[[], Awaitable[Any]],
        *,
        interval: IntervalSpec = DEFAULT_POLL_SECONDS,
        sleep_first: bool = True,
        enabled_check: Optional[Callable[[], bool]] = None,
        on_error: Optional[Callable[[Exception], None]] = None,
        min_interval: float = MIN_POLL_SECONDS,
    ) -> None:
        self.name = name
        self._step = step
        self._interval = interval
        self._sleep_first = sleep_first
        self._enabled_check = enabled_check
        self._on_error = on_error
        self._min_interval = min_interval
        self._task: Optional[asyncio.Task] = None
        self._running: bool = False

    @property
    def is_running(self) -> bool:
        return self._running and self._task is not None and not self._task.done()

    def enabled(self) -> bool:
        if self._enabled_check is None:
            return True
        return bool(self._enabled_check())

    def poll_seconds(self) -> float:
        raw = self._interval() if callable(self._interval) else self._interval
        return clamp_interval(raw, minimum=self._min_interval)

    def _handle_error(self, exc: Exception) -> None:
        if self._on_error is not None:
            self._on_error(exc)
        else:
            logger.warning("%s step failed", self.name, exc_info=True)

    async def run_loop(self) -> None:
        """Execute the polling loop until cancelled."""
        while True:
            if self._sleep_first:
                try:
                    await asyncio.sleep(self.poll_seconds())
                except asyncio.CancelledError:
                    break
            try:
                await self._step()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                self._handle_error(exc)
            if not self._sleep_first:
                try:
                    await asyncio.sleep(self.poll_seconds())
                except asyncio.CancelledError:
                    break

    def start(self) -> bool:
        """Start the worker task if enabled and not already running."""
        if not self.enabled() or self.is_running:
            return False
        self._running = True
        self._task = asyncio.get_running_loop().create_task(self.run_loop())
        return True

    async def stop(self) -> None:
        """Cancel and await the worker task cleanly."""
        self._running = False
        task = self._task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._task = None


class WorkerRegistry:
    """Lightweight registry for starting and stopping startup background workers."""

    def __init__(self) -> None:
        self._workers: list[PollingWorker] = []

    @property
    def workers(self) -> tuple[PollingWorker, ...]:
        return tuple(self._workers)

    def register(self, worker: PollingWorker) -> PollingWorker:
        if worker not in self._workers:
            self._workers.append(worker)
        return worker

    def start_all(self) -> None:
        for worker in self._workers:
            worker.start()

    async def stop_all(self) -> None:
        for worker in self._workers:
            await worker.stop()


startup_workers = WorkerRegistry()


def _ensure_default_startup_workers() -> None:
    from game_service import league_clock_watcher, notification_watcher

    startup_workers.register(league_clock_watcher.worker)
    startup_workers.register(notification_watcher.worker)


def start_startup_workers() -> None:
    """Ensure default startup watchers are registered and start them all."""
    _ensure_default_startup_workers()
    startup_workers.start_all()


async def stop_startup_workers() -> None:
    """Stop all registered startup background workers."""
    await startup_workers.stop_all()
