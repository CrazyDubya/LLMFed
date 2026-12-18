"""
Auto-Ticker Scheduler - makes the wrestling world run on its own clock.

Runs as an asyncio background task inside the FastAPI process.
Each interval it advances every active world by one game day,
then broadcasts results to connected WebSocket clients.
"""

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Optional

from sqlalchemy.orm import Session

from agent_service.database import SessionLocal
from models.game_models import WorldDB
from sqlalchemy import select

logger = logging.getLogger(__name__)


class AutoScheduler:
    """Background scheduler that auto-ticks game worlds."""

    def __init__(self):
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._interval_seconds: float = 60.0  # default: 1 game-day per 60 real seconds
        self._paused_worlds: set[str] = set()
        self._tick_count: int = 0
        self._last_tick_at: Optional[str] = None
        self._errors: list[str] = []

    @property
    def is_running(self) -> bool:
        return self._running and self._task is not None and not self._task.done()

    def status(self) -> dict:
        return {
            "running": self.is_running,
            "interval_seconds": self._interval_seconds,
            "ticks_completed": self._tick_count,
            "last_tick_at": self._last_tick_at,
            "paused_worlds": list(self._paused_worlds),
            "recent_errors": self._errors[-5:],
        }

    async def start(self, interval_seconds: float = None):
        """Start the auto-ticker loop."""
        if self.is_running:
            logger.warning("AutoScheduler already running")
            return
        if interval_seconds is not None:
            self._interval_seconds = max(10.0, interval_seconds)  # floor: 10s
        self._running = True
        self._task = asyncio.create_task(self._loop())
        logger.info("AutoScheduler started (interval=%ss)", self._interval_seconds)

    async def stop(self):
        """Stop the auto-ticker loop."""
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("AutoScheduler stopped")

    def set_interval(self, seconds: float):
        """Change tick interval (minimum 10 seconds)."""
        self._interval_seconds = max(10.0, seconds)

    def pause_world(self, world_id: str):
        self._paused_worlds.add(world_id)

    def resume_world(self, world_id: str):
        self._paused_worlds.discard(world_id)

    # ----- internal loop -----

    async def _loop(self):
        """Main ticker loop - advances all active worlds each interval."""
        while self._running:
            try:
                await self._tick_all_worlds()
                self._tick_count += 1
                self._last_tick_at = datetime.now(timezone.utc).isoformat()
            except Exception as e:
                msg = f"Scheduler tick error: {e}"
                logger.error(msg, exc_info=True)
                self._errors.append(msg)
                if len(self._errors) > 50:
                    self._errors = self._errors[-25:]

            try:
                await asyncio.sleep(self._interval_seconds)
            except asyncio.CancelledError:
                break

    async def _tick_all_worlds(self):
        """Advance every non-paused world by one game day and broadcast."""
        # Import here to avoid circular imports at module level
        from api_gateway import websocket_hub

        # Run DB work in a thread so we don't block the event loop
        loop = asyncio.get_running_loop()
        results = await loop.run_in_executor(None, self._tick_worlds_sync)

        for world_id, result in results.items():
            await websocket_hub.publish_tick(world_id, result, auto=True)

    def _tick_worlds_sync(self) -> Dict[str, dict]:
        """Synchronous DB work: tick each world and return results."""
        from game_service.world_ticker import WorldTicker

        db: Session = SessionLocal()
        results: Dict[str, dict] = {}
        try:
            worlds = list(db.scalars(select(WorldDB).where(WorldDB.is_active)).all())
            from game_service import advance_jobs, league_clock, turn_service

            for world in worlds:
                if world.id in self._paused_worlds:
                    continue
                # A player's background advance has the world.
                if advance_jobs.is_busy(world.id):
                    continue
                # A world on the league clock moves at its deadline, not every interval.
                if league_clock.is_on(world):
                    result = self._run_league_deadline(db, world)
                    if result is not None:
                        results[world.id] = result
                    continue
                # A ready-check world waits for its players, not the clock.
                if turn_service.is_shared(world) and turn_service.tick_mode(world) == turn_service.READY:
                    continue
                try:
                    from game_service.snapshot_service import get_world_lock
                    with get_world_lock(world.id):
                        if advance_jobs.is_busy(world.id):
                            continue
                        ticker = WorldTicker(db, world.id)
                        result = ticker.tick(1)
                        db.commit()
                    results[world.id] = result
                except Exception as e:
                    db.rollback()
                    msg = f"Tick failed for world {world.id}: {e}"
                    logger.error(msg)
                    self._errors.append(msg)
        finally:
            db.close()
        return results

    def _run_league_deadline(self, db: Session, world: WorldDB) -> Optional[dict]:
        from game_service import league_clock

        try:
            return league_clock.run_locked(db, world)
        except Exception as e:
            msg = f"League clock failed for world {world.id}: {e}"
            logger.error(msg)
            self._errors.append(msg)
            return None


# Singleton
scheduler = AutoScheduler()
