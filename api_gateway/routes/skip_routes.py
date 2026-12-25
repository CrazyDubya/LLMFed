"""Skipping seasons: the franchises play by themselves until everyone comes back."""

from typing import Any, Dict, List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from agent_service.database import get_db_sync
from api_gateway.routes import advance_routes
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs, turn_service
from game_service.franchise import skips
from game_service.snapshot_service import get_world_lock
from game_service.world_service import get_player_for_user, get_world
from models.core_models import PlayerDB, WorldDB
from models.franchise_models import SeasonSkipDB

router = APIRouter(prefix="/game", tags=["game-season-skips"])


class Proposal(BaseModel):
    seasons: int = Field(ge=1, le=skips.MAX_SEASONS)
    stop_on: List[str] = Field(default_factory=list, max_length=len(skips.STOPS))
    play_between: int = Field(default=0, ge=0, le=skips.MAX_PLAY)


class Agreement(BaseModel):
    stop_on: List[str] = Field(default_factory=list, max_length=len(skips.STOPS))


def _player(db: Session, world_id: str, user: TokenData) -> tuple[WorldDB, PlayerDB]:
    try:
        return get_world(db, world_id), get_player_for_user(db, user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="World not found")


def _skip(db: Session, world_id: str, skip_id: str) -> SeasonSkipDB:
    found = db.get(SeasonSkipDB, skip_id)
    if found is None or found.world_id != world_id:
        raise HTTPException(status_code=404, detail="Skip not found")
    return found


def _claim(db: Session, world: WorldDB, player: PlayerDB, skip: SeasonSkipDB, days: int) -> advance_jobs.AdvanceJob:
    return advance_jobs.start(world.id, player.user_id, days, world.current_game_date,
                              until=advance_jobs.UNTIL_SEASON, skip_id=skip.id)


def _start_if_ready(db: Session, world: WorldDB, player: PlayerDB, skip: SeasonSkipDB) -> advance_jobs.AdvanceJob | None:
    """Everyone has agreed: checkpoint, hand over and claim the world. The caller holds the world lock."""
    if skips.missing(db, skip):
        db.commit()
        return None
    if advance_jobs.is_busy(world.id):
        raise HTTPException(status_code=409, detail="The world is already advancing. Try again when it stops.")
    try:
        days = skips.begin(db, world, skip)
    except skips.SkipError as e:
        db.commit()  # everyone's yes is kept
        raise HTTPException(status_code=409, detail=str(e)) from e
    db.commit()
    return _claim(db, world, player, skip, days)


def _act(db: Session, world_id: str, user: TokenData, act) -> tuple[WorldDB, PlayerDB, advance_jobs.AdvanceJob | None]:
    world, player = _player(db, world_id, user)
    with get_world_lock(world_id):
        db.refresh(world)
        try:
            job = act(world, player)
        except (skips.SkipError, advance_jobs.AdvanceBusy) as e:
            db.rollback()
            raise HTTPException(status_code=409, detail=str(e)) from e
    return world, player, job


@router.get("/worlds/{world_id}/skips")
def api_skips(world_id: str, current_user: TokenData = Depends(get_current_user),
              db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """The skip under way or proposed, and the catch-up for the last one. Your own franchise's part only."""
    world, player = _player(db, world_id, current_user)
    return skips.view(db, world, player)


@router.post("/worlds/{world_id}/skips")
async def api_propose(world_id: str, data: Proposal, current_user: TokenData = Depends(get_current_user),
                      db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Propose skipping seasons. It starts at once when nobody else runs a promotion here."""
    def act(world, player):
        skip = skips.propose(db, world, player, data.seasons, stop_on=data.stop_on, play_between=data.play_between)
        return _start_if_ready(db, world, player, skip)

    world, player, job = await run_in_threadpool(_act, db, world_id, current_user, act)
    if job is not None:
        await advance_routes.launch(job, db)
    return skips.view(db, world, player)


@router.post("/worlds/{world_id}/skips/{skip_id}/agree")
async def api_agree(world_id: str, skip_id: str, data: Agreement = Agreement(),
                    current_user: TokenData = Depends(get_current_user),
                    db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Say yes, and what should stop it for you. The last yes starts it."""
    def act(world, player):
        skip = _skip(db, world_id, skip_id)
        skips.agree(db, skip, player, data.stop_on)
        return _start_if_ready(db, world, player, skip)

    world, player, job = await run_in_threadpool(_act, db, world_id, current_user, act)
    if job is not None:
        await advance_routes.launch(job, db)
    return skips.view(db, world, player)


@router.post("/worlds/{world_id}/skips/{skip_id}/decline")
def api_decline(world_id: str, skip_id: str, current_user: TokenData = Depends(get_current_user),
                db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Say no, or take your own proposal back."""
    def act(world, player):
        if not player.federation_id:
            raise skips.SkipError("Only someone who runs a promotion here has a say in this.")
        skips.decline(db, _skip(db, world_id, skip_id), player)
        db.commit()

    world, player, _job = _act(db, world_id, current_user, act)
    return skips.view(db, world, player)


@router.post("/worlds/{world_id}/skips/{skip_id}/resume")
async def api_resume(world_id: str, skip_id: str, current_user: TokenData = Depends(get_current_user),
                     db: Session = Depends(get_db_sync)) -> Dict[str, Any]:
    """Pick up a skip the server dropped partway. Whoever proposed it, or the host."""
    def act(world, player):
        skip = _skip(db, world_id, skip_id)
        if skip.proposed_by != player.id and not turn_service.may_advance(world, player.user_id):
            raise HTTPException(status_code=403, detail="Only whoever proposed it, or the host, can carry on.")
        if skip.status != "running" or not skips.left(skip):
            raise skips.SkipError("There's nothing left to carry on.")
        return _claim(db, world, player, skip, skips.left(skip))

    world, player, job = await run_in_threadpool(_act, db, world_id, current_user, act)
    assert job is not None
    await advance_routes.launch(job, db)
    return skips.view(db, world, player)
