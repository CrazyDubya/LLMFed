"""Day advances as background jobs, with each day streamed over the world's WebSocket."""

import asyncio
import logging
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from agent_service.database import get_db_sync
from api_gateway import websocket_hub
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs, away_digest_service, turn_service
from game_service.snapshot_service import get_world_lock
from game_service.world_service import get_player_for_user, get_world
from game_service.world_ticker import WorldTicker
from models.core_models import WorldDB

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/game", tags=["game-advance"])


class AdvanceRequest(BaseModel):
    days: int = Field(default=1, ge=1, le=advance_jobs.MAX_DAYS)
    until: Optional[Literal["next_ppv"]] = None


class AdvanceJobResponse(BaseModel):
    id: str
    world_id: str
    started_by: str
    status: Literal["running", "done", "stopped", "failed"]
    days_total: int
    days_done: int
    until: Optional[str] = None
    ppv_name: Optional[str] = None
    skip_id: Optional[str] = None
    note: Optional[str] = None
    start_date: str
    target_date: str
    game_date: str
    stop_requested: bool
    error: Optional[str] = None
    started_at: str
    finished_at: Optional[str] = None


# Running jobs, held so the event loop doesn't drop them.
_tasks: set = set()


def _world_and_player(db: Session, world_id: str, user: TokenData):
    try:
        world = get_world(db, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")
    try:
        player = get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        if user.role != "admin":
            raise HTTPException(status_code=404, detail="No player in this world")
        player = None
    return world, player


def _start(db: Session, world_id: str, data: AdvanceRequest, user: TokenData) -> advance_jobs.AdvanceJob:
    world, player = _world_and_player(db, world_id, user)
    if player is None:
        raise HTTPException(status_code=404, detail="No player in this world")
    with get_world_lock(world_id):
        db.refresh(world)
        if not turn_service.may_advance(world, user.user_id, user.role == "admin"):
            hint = " Mark yourself ready instead." if turn_service.tick_mode(world) == turn_service.READY else ""
            raise HTTPException(status_code=403, detail="Only the host can advance this world." + hint)
        days, ppv_name = data.days, None
        try:
            if data.until == advance_jobs.UNTIL_NEXT_PPV:
                days, ppv_name = advance_jobs.days_to_next_ppv(db, player.federation_id, world.current_game_date)
            return advance_jobs.start(world_id, user.user_id, days, world.current_game_date,
                                      until=data.until, ppv_name=ppv_name)
        except advance_jobs.AdvanceBusy as e:
            raise HTTPException(status_code=409, detail=str(e))
        except advance_jobs.AdvanceRefused as e:
            raise HTTPException(status_code=400, detail=str(e))


def _advance_one_day(sessions: sessionmaker, world_id: str) -> dict:
    with sessions() as db, get_world_lock(world_id):
        return WorldTicker(db, world_id).tick(1)


async def _publish(job: advance_jobs.AdvanceJob) -> None:
    try:
        await websocket_hub.publish_advance(job.to_dict())
    except Exception:  # a dropped socket must not stop the world
        logger.warning("Could not publish advance progress for world %s", job.world_id, exc_info=True)


async def run_job(job: advance_jobs.AdvanceJob, sessions: sessionmaker) -> None:
    """Advance one day at a time until the job is done, stopped or fails."""
    try:
        while job.days_done < job.days_total:
            if job.stop_requested:
                job.finish(advance_jobs.STOPPED)
                break
            result = await run_in_threadpool(_advance_one_day, sessions, job.world_id)
            job.day_done(result["new_game_date"])
            if job.skip_id:
                # Nobody watched these days go by, so nobody is caught up. The skip keeps its own record.
                job.note = await run_in_threadpool(_skip_day, sessions, job)
                if job.note:
                    job.finish(advance_jobs.STOPPED)
                    break
            else:
                try:
                    await run_in_threadpool(_mark_seen, sessions, job)
                except Exception:
                    logger.warning("Could not mark %s caught up in world %s", job.started_by, job.world_id,
                                   exc_info=True)
            try:
                await websocket_hub.publish_tick(job.world_id, result, auto=False)
            except Exception:
                logger.warning("Could not publish tick for world %s", job.world_id, exc_info=True)
            if job.days_done < job.days_total:
                await _publish(job)
        else:
            job.finish(advance_jobs.DONE)
    except asyncio.CancelledError:
        job.finish(advance_jobs.FAILED, "The server restarted partway through. The days before it were kept.")
        raise  # a skip stays "running" in its row, and can be picked up again
    except Exception:
        logger.exception("Advance job %s failed in world %s", job.id, job.world_id)
        job.finish(
            advance_jobs.FAILED,
            f"The advance stopped on day {job.days_done + 1}. The days before it were kept.",
        )
    if job.skip_id:
        try:
            await run_in_threadpool(_skip_over, sessions, job)
        except Exception:
            logger.exception("Could not close season skip %s", job.skip_id)
    await _publish(job)


async def launch(job: advance_jobs.AdvanceJob, db: Session) -> None:
    """Start a claimed job in the background."""
    sessions = sessionmaker(bind=db.get_bind(), autoflush=False)
    await _publish(job)
    task = asyncio.get_running_loop().create_task(run_job(job, sessions))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


def _skip_day(sessions: sessionmaker, job: advance_jobs.AdvanceJob) -> Optional[str]:
    from game_service.franchise import skips
    assert job.skip_id
    with sessions() as db, get_world_lock(job.world_id):
        note = skips.after_day(db, job.skip_id)
        db.commit()
        return note


def _skip_over(sessions: sessionmaker, job: advance_jobs.AdvanceJob) -> None:
    from game_service.franchise import skips
    assert job.skip_id
    with sessions() as db, get_world_lock(job.world_id):
        skips.finish(db, job.skip_id, job.status, job.note)
        db.commit()


def _mark_seen(sessions: sessionmaker, job: advance_jobs.AdvanceJob) -> None:
    """Whoever started the advance watched those days go by."""
    with sessions() as db:
        world = db.get(WorldDB, job.world_id)
        if world is not None:
            away_digest_service.mark_seen_for(db, world.id, world.current_tick, job.started_by)
            db.commit()


@router.post("/worlds/{world_id}/advance", response_model=AdvanceJobResponse, status_code=202)
async def api_start_advance(
    world_id: str,
    data: AdvanceRequest = AdvanceRequest(),
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Start advancing the world by N days, or to the day before your next PPV.

    Returns at once. Each day arrives over the world's WebSocket as a ``tick``
    message, with an ``advance`` message carrying the job's progress.
    """
    job = await run_in_threadpool(_start, db, world_id, data, current_user)
    await launch(job, db)
    return job.to_dict()


@router.get("/worlds/{world_id}/advance", response_model=Optional[AdvanceJobResponse])
def api_get_advance(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """The running advance, or the last one, if any. Players in the world only."""
    _world_and_player(db, world_id, current_user)
    job = advance_jobs.current(world_id)
    return job.to_dict() if job else None


def _stop(db: Session, world_id: str, user: TokenData) -> advance_jobs.AdvanceJob:
    world, player = _world_and_player(db, world_id, user)
    running = advance_jobs.current(world_id)
    if running is None or running.status != advance_jobs.RUNNING:
        raise HTTPException(status_code=409, detail="Nothing is advancing.")
    allowed = (
        user.role == "admin"
        or running.started_by == user.user_id
        or (player is not None and turn_service.may_advance(world, user.user_id))
    )
    if not allowed:
        raise HTTPException(status_code=403, detail="Only whoever started the advance, or the host, can stop it.")
    return advance_jobs.request_stop(world_id) or running


@router.post("/worlds/{world_id}/advance/stop", response_model=AdvanceJobResponse)
async def api_stop_advance(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Stop the running advance after the day it's on. Whoever started it, or the host."""
    job = await run_in_threadpool(_stop, db, world_id, current_user)
    await _publish(job)
    return job.to_dict()
