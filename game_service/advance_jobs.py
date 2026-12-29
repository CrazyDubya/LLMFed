"""Day advances that run in the background.

A long advance (up to 30 days, or up to the day before the next PPV) used to
run inside one HTTP request. Now the request starts a job and returns at once;
the job advances one day at a time, each day in its own transaction under the
world lock, and the route streams each day over the world's WebSocket.

One job per world at a time. While it runs, direct ticks, ready votes and the
auto-scheduler leave that world alone. Jobs live in this process's memory, the
same way the world locks do.
"""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from game_service.ppv_calendar_service import get_next_ppv
from game_service.world_ticker import advance_game_date

MAX_DAYS = 30
# How far ahead "advance to the next PPV" will go.
MAX_PPV_DAYS = 60

RUNNING, DONE, STOPPED, FAILED = "running", "done", "stopped", "failed"
UNTIL_NEXT_PPV = "next_ppv"
UNTIL_SEASON = "season"


class AdvanceBusy(Exception):
    """Another advance is already running in this world."""


class AdvanceRefused(ValueError):
    """The advance can't start as asked."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


@dataclass
class AdvanceJob:
    world_id: str
    started_by: str
    days_total: int
    start_date: str
    until: Optional[str] = None
    ppv_name: Optional[str] = None
    skip_id: Optional[str] = None  # set when the days belong to a stretch of skipped seasons
    note: Optional[str] = None  # why it stopped, for everyone in the world
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    days_done: int = 0
    status: str = RUNNING
    game_date: Optional[str] = None
    error: Optional[str] = None
    stop_requested: bool = False
    started_at: str = field(default_factory=_now)
    finished_at: Optional[str] = None
    finished: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def target_date(self) -> str:
        return advance_game_date(self.start_date, self.days_total)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "world_id": self.world_id,
            "started_by": self.started_by,
            "status": self.status,
            "days_total": self.days_total,
            "days_done": self.days_done,
            "until": self.until,
            "ppv_name": self.ppv_name,
            "skip_id": self.skip_id,
            "note": self.note,
            "start_date": self.start_date,
            "target_date": self.target_date,
            "game_date": self.game_date or self.start_date,
            "stop_requested": self.stop_requested,
            "error": self.error,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
        }

    def day_done(self, game_date: str) -> None:
        self.days_done += 1
        self.game_date = game_date

    def finish(self, status: str, error: Optional[str] = None) -> None:
        self.status = status
        self.error = error
        self.finished_at = _now()
        _release(self)
        self.finished.set()


_guard = threading.Lock()
_running: dict[str, AdvanceJob] = {}
_latest: dict[str, AdvanceJob] = {}


def _release(job: AdvanceJob) -> None:
    with _guard:
        if _running.get(job.world_id) is job:
            del _running[job.world_id]


def is_busy(world_id: str) -> bool:
    with _guard:
        return world_id in _running


def current(world_id: str) -> Optional[AdvanceJob]:
    """The running job, else the last one this process ran for the world."""
    with _guard:
        return _running.get(world_id) or _latest.get(world_id)


def days_to_next_ppv(db: Session, federation_id: Optional[str], current_date: str) -> tuple[int, str]:
    """Days from today to the day before the next PPV, and the PPV's name.

    The advance stops the day before so the PPV card is still open to book;
    the next one-day advance runs the show.
    """
    if not federation_id:
        raise AdvanceRefused("Only a promoter has a PPV to advance to.")
    ppv = get_next_ppv(db, federation_id, current_date)
    if ppv is None:
        raise AdvanceRefused("You have no PPV coming up.")
    days = (datetime.strptime(ppv.scheduled_date, "%Y-%m-%d")
            - datetime.strptime(current_date, "%Y-%m-%d")).days - 1
    if days < 1:
        raise AdvanceRefused(f"{ppv.name} is tomorrow. Book its card, then advance one day to run it.")
    if days > MAX_PPV_DAYS:
        raise AdvanceRefused(
            f"{ppv.name} is more than {MAX_PPV_DAYS} days away. Advance by days instead."
        )
    return days, ppv.name


def start(world_id: str, user_id: str, days: int, start_date: str,
          until: Optional[str] = None, ppv_name: Optional[str] = None, skip_id: Optional[str] = None) -> AdvanceJob:
    """Claim the world for a new job. Raises AdvanceBusy if one is running."""
    if until is None and not 1 <= days <= MAX_DAYS:
        raise AdvanceRefused(f"days must be 1-{MAX_DAYS}")
    job = AdvanceJob(world_id=world_id, started_by=user_id, days_total=days,
                     start_date=start_date, until=until, ppv_name=ppv_name, skip_id=skip_id)
    with _guard:
        if world_id in _running:
            raise AdvanceBusy("The world is already advancing.")
        _running[world_id] = job
        _latest[world_id] = job
    return job


def request_stop(world_id: str) -> Optional[AdvanceJob]:
    """Ask the running job to stop after the day it's on."""
    with _guard:
        job = _running.get(world_id)
    if job is not None:
        job.stop_requested = True
    return job


def reset() -> None:
    """Forget every job. For tests."""
    with _guard:
        _running.clear()
        _latest.clear()
