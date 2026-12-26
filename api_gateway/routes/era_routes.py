"""Long runs: play hundreds to a million seasons on from a world, read what happened, and come back to it."""

import asyncio
import logging
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from typing import Any, Dict, List, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, sessionmaker
from starlette.concurrency import run_in_threadpool

from agent_service.database import get_db_sync
from api_gateway.security import TokenData, get_current_user
from game_service import turn_service
from game_service.eras import bridge, runs, work
from game_service.snapshot_service import get_world_lock
from game_service.world_service import get_player_for_user, get_world
from models.core_models import PlayerDB, WorldDB
from models.era_models import EraMomentDB, EraRunDB

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/game", tags=["game-eras"])

_tasks: set = set()
_pool: Optional[ProcessPoolExecutor] = None


class NewRun(BaseModel):
    years: int = Field(ge=1, le=runs.LONGEST)
    name: Optional[str] = Field(default=None, max_length=100)
    stop_on: List[str] = Field(default_factory=list, max_length=len(work.STOPS))


class Further(BaseModel):
    years: Optional[int] = Field(default=None, ge=1, le=runs.LONGEST)
    stop_on: Optional[List[str]] = Field(default=None, max_length=len(work.STOPS))


class Estate(BaseModel):
    will: Optional[Dict[str, Any]] = None
    note: Optional[Dict[str, Any]] = None


class Life(BaseModel):
    heir: str = Field(min_length=1, max_length=100)
    sheet: Dict[str, Any]


class Return(BaseModel):
    moment_id: str
    name: str = Field(min_length=1, max_length=100)


def _world(db: Session, world_id: str, user: TokenData) -> WorldDB:
    try:
        world = get_world(db, world_id)
        get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")
    return world


def _host(db: Session, world_id: str, user: TokenData) -> WorldDB:
    world = _world(db, world_id, user)
    if not turn_service.may_advance(world, user.user_id):
        raise HTTPException(status_code=403, detail="Only the host can start, stop or come back from a long run.")
    return world


def _run(db: Session, world_id: str, run_id: str) -> EraRunDB:
    run = db.get(EraRunDB, run_id)
    if run is None or run.from_world_id != world_id:
        raise HTTPException(status_code=404, detail="Long run not found")
    return run


def _try(act, *args, **kwargs):
    try:
        return act(*args, **kwargs)
    except runs.EraError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e


# -- playing it in the background --------------------------------------------

def pool() -> ProcessPoolExecutor:
    """One worker process for every run on this server, so a million seasons never slow a page down."""
    global _pool
    if _pool is None:
        _pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
    return _pool


async def play(run_id: str, sessions: sessionmaker) -> None:
    global _pool
    try:
        while True:
            job = await run_in_threadpool(_next, sessions, run_id)
            if job is None:
                return
            done = await asyncio.get_running_loop().run_in_executor(pool(), _stretch, job)
            if not await run_in_threadpool(_write, sessions, run_id, done):
                return
    except asyncio.CancelledError:
        raise  # it stays "running" and can be picked up again
    except Exception:
        logger.exception("Long run %s failed", run_id)
        _pool = None
        await run_in_threadpool(_failed, sessions, run_id)


def _stretch(job: Dict[str, Any]) -> Dict[str, Any]:
    return work.stretch(job["raw"], job["end"], stops=job["stops"], loose=job["loose"])


def _next(sessions: sessionmaker, run_id: str) -> Optional[Dict[str, Any]]:
    with sessions() as db:
        run = db.get(EraRunDB, run_id)
        return runs.job(db, run) if run is not None and run.status == runs.RUNNING else None


def _write(sessions: sessionmaker, run_id: str, done: Dict[str, Any]) -> bool:
    with sessions() as db:
        run = db.get(EraRunDB, run_id)
        if run is None or run.status != runs.RUNNING:
            return False
        more = runs.absorb(db, run, done)
        db.commit()
        return more


def _failed(sessions: sessionmaker, run_id: str) -> None:
    with sessions() as db:
        run = db.get(EraRunDB, run_id)
        if run is not None:
            runs.fail(db, run)
            db.commit()


_playing: set = set()


def launch(run_id: str, db: Session) -> None:
    sessions = sessionmaker(bind=db.get_bind(), autoflush=False)
    _playing.add(run_id)
    task = asyncio.get_running_loop().create_task(play(run_id, sessions))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    task.add_done_callback(lambda _: _playing.discard(run_id))


# -- the routes --------------------------------------------------------------

@router.get("/worlds/{world_id}/eras")
def api_runs(world_id: str, current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The long runs that started from this world."""
    world = _world(db, world_id, current_user)
    rows = db.query(EraRunDB).filter(EraRunDB.from_world_id == world_id).order_by(EraRunDB.created_at.desc()).all()
    here = (world.world_config or {}).get(bridge.CONFIG) or {}
    return {
        "runs": [runs.brief(db, r) for r in rows], "host": turn_service.may_advance(world, current_user.user_id), "longest": runs.LONGEST,
        "stops": work.STOPS, "from_year": bridge.next_season(world),
        "came_from": {k: here.get(k) for k in ("year", "era", "year_offset")} if here else None,
        "estate": _estate(db, world_id, current_user), "worlds": _made_from(db, world_id, current_user),
    }


def _made_from(db: Session, world_id: str, user: TokenData) -> List[Dict[str, str]]:
    """The full worlds that came out of this one's long runs, where you have a seat. Nothing else tells you where they are."""
    rows = db.query(WorldDB.id, WorldDB.name, WorldDB.world_config).join(PlayerDB, PlayerDB.world_id == WorldDB.id).filter(
        PlayerDB.user_id == user.user_id).order_by(WorldDB.created_at.desc()).all()
    return [{"id": r.id, "name": r.name} for r in rows if ((r.world_config or {}).get(bridge.CONFIG) or {}).get("from") == world_id]


def _estate(db: Session, world_id: str, user: TokenData) -> Optional[Dict[str, Any]]:
    """Who you are in a world that came out of a long run. Yours alone."""
    from game_service.franchise import guidance
    player = get_player_for_user(db, user.user_id, world_id)
    row = guidance.row(db, player.federation_id) if player.federation_id else None
    return ((row.memory if row is not None else None) or {}).get("estate")


@router.post("/worlds/{world_id}/eras", status_code=201)
async def api_create(world_id: str, data: NewRun, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Copy this world into a long run and wait there, so everyone can write a will first. ``go`` starts it."""
    def make():
        world = _host(db, world_id, current_user)
        with get_world_lock(world_id):
            run = _try(runs.create, db, world, current_user.user_id, data.years, data.name, data.stop_on)
            db.commit()
            return runs.view(db, run, current_user.user_id)
    return await run_in_threadpool(make)


@router.get("/worlds/{world_id}/eras/{run_id}")
def api_view(world_id: str, run_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Where a run stands now. Your own house in full, everyone else's from the outside."""
    _world(db, world_id, current_user)
    return runs.view(db, _run(db, world_id, run_id), current_user.user_id)


@router.get("/worlds/{world_id}/eras/{run_id}/pages")
def api_pages(world_id: str, run_id: str, kind: Literal["era", "generation", "season", "trouble"] = "era",
              before: Optional[int] = Query(default=None), limit: int = Query(default=runs.PAGE, ge=1, le=100),
              current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The history, newest first."""
    _world(db, world_id, current_user)
    rows = runs.pages(db, _run(db, world_id, run_id), current_user.user_id, kind, before, limit)
    return {"pages": rows, "before": rows[-1]["year"] if len(rows) == limit else None}


@router.post("/worlds/{world_id}/eras/{run_id}/go")
async def api_go(world_id: str, run_id: str, data: Further = Further(), current_user: TokenData = Depends(get_current_user),
                 db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Start it, carry on after a stop, or go further."""
    def begin():
        _host(db, world_id, current_user)
        run = _run(db, world_id, run_id)
        if run.status == runs.RUNNING and run.id not in _playing:
            run.status = runs.STOPPED  # the server restarted under it
        _try(runs.start, db, run, data.years, data.stop_on)
        db.commit()
        return runs.brief(db, run)
    out = await run_in_threadpool(begin)
    launch(run_id, db)
    return out


@router.post("/worlds/{world_id}/eras/{run_id}/stop")
def api_stop(world_id: str, run_id: str, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Stop after the seasons it's on."""
    _host(db, world_id, current_user)
    run = _run(db, world_id, run_id)
    if run.status != runs.RUNNING:
        raise HTTPException(status_code=409, detail="It isn't running.")
    if run.id in _playing:
        runs.ask_to_stop(run)
    else:
        run.status, run.note = runs.STOPPED, "Stopped early."
        db.commit()
    return runs.brief(db, run)


@router.delete("/worlds/{world_id}/eras/{run_id}", status_code=204)
def api_remove(world_id: str, run_id: str, current_user: TokenData = Depends(get_current_user), db: Session = Depends(get_db_sync)) -> None:
    """Remove a run and its history. Worlds that came out of it stay."""
    _host(db, world_id, current_user)
    _try(runs.remove, db, _run(db, world_id, run_id))
    db.commit()


@router.put("/worlds/{world_id}/eras/{run_id}/estate")
def api_estate(world_id: str, run_id: str, data: Estate, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Your will, read aloud when your franchise changes hands, and your note, which only your heir ever sees."""
    _world(db, world_id, current_user)
    run = _run(db, world_id, run_id)
    _try(runs.write_estate, db, run, current_user.user_id, data.will, data.note)
    db.commit()
    return runs.view(db, run, current_user.user_id)


@router.put("/worlds/{world_id}/eras/{run_id}/heir")
def api_heir(world_id: str, run_id: str, data: Life, current_user: TokenData = Depends(get_current_user),
             db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Give one of your heirs a life written elsewhere, as an heir sheet."""
    _world(db, world_id, current_user)
    run = _run(db, world_id, run_id)
    _try(runs.bring_life, db, run, current_user.user_id, data.heir, data.sheet)
    db.commit()
    return runs.view(db, run, current_user.user_id)


@router.post("/worlds/{world_id}/eras/{run_id}/return", status_code=201)
def api_return(world_id: str, run_id: str, data: Return, current_user: TokenData = Depends(get_current_user),
               db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Come back: a full world from a moment of the run, with everyone at the head of the house they left."""
    source = _host(db, world_id, current_user)
    run = _run(db, world_id, run_id)
    moment = db.get(EraMomentDB, data.moment_id)
    if moment is None or moment.run_id != run.id:
        raise HTTPException(status_code=404, detail="That moment isn't kept any more.")
    if run.status == runs.RUNNING:
        raise HTTPException(status_code=409, detail="Stop the run first.")
    made = bridge.to_world(db, run, moment, source, current_user.user_id, data.name)
    db.commit()
    return {"world_id": made["world"].id, "name": made["world"].name, "agents": made["agents"]}
