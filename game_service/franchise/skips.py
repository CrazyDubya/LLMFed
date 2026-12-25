"""Seasons the franchises play by themselves, so their owners can come back for the next one.

Someone proposes a skip: so many seasons, ending on the morning of a new one.
Everyone who runs a promotion in the world agrees first, agents included. Then
a checkpoint is saved, every franchise is put on autopilot for the stretch, and
the ordinary game plays it day by day in the background: the same shows,
contracts and decisions as if someone had been there.

Each owner says what should stop it for them. The world is told only that a
franchise needs its owner; why is for that owner alone. As each season ends a
chapter is written for the catch-up (``catch_up``).

A world can also keep a rhythm: play so many seasons, skip so many, again and
again. Each round is still proposed and agreed.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service.franchise import autopilot, catch_up, guidance as guidance_service, ledger
from models.franchise_models import SeasonSkipDB
from models.game_models import ContractDB, GameFederationDB, GameWrestlerDB, PlayerDB, WorldDB

MAX_SEASONS = 10
MAX_PLAY = 10
RHYTHM = "season_rhythm"
PRESTIGE_FALL = 15
STOPS = {
    "broke": "We run out of money",
    "star_leaves": "Someone I protect or build around leaves",
    "my_call": "A decision I kept is waiting for me",
    "prestige_falls": f"Our prestige falls {PRESTIGE_FALL} points",
}
OPEN = ("proposed", "running")


class SkipError(ValueError):
    """A skip that can't be made as asked; the message is for the player."""


def _name(db: Session, player_id: str) -> str:
    player = db.get(PlayerDB, player_id)
    fed = db.get(GameFederationDB, player.federation_id) if player is not None and player.federation_id else None
    return fed.name if fed is not None else "A promoter"


def _until(today: str, seasons: int) -> str:
    """The first morning of the season to come back for. A season under way counts as the first one skipped."""
    return f"{int(today[:4]) + seasons:04d}-01-01"


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _clean_stops(stop_on: Optional[List[str]]) -> Dict[str, Any]:
    stop_on = list(dict.fromkeys(stop_on or []))
    if not set(stop_on) <= set(STOPS):
        raise SkipError("That isn't something that can stop a skip.")
    return {"stop_on": stop_on}


def open_skip(db: Session, world_id: str) -> Optional[SeasonSkipDB]:
    return db.query(SeasonSkipDB).filter(
        SeasonSkipDB.world_id == world_id, SeasonSkipDB.status.in_(OPEN)).order_by(SeasonSkipDB.created_at.desc()).first()


def propose(db: Session, world: WorldDB, player: PlayerDB, seasons: int, *, stop_on: Optional[List[str]] = None,
            play_between: int = 0) -> SeasonSkipDB:
    if not player.federation_id:
        raise SkipError("Only someone who runs a promotion can propose a skip.")
    if not 1 <= seasons <= MAX_SEASONS:
        raise SkipError(f"Skip 1 to {MAX_SEASONS} seasons at a time.")
    if not 0 <= play_between <= MAX_PLAY:
        raise SkipError(f"Play 0 to {MAX_PLAY} seasons between skips.")
    if open_skip(db, world.id) is not None:
        raise SkipError("There's already a skip proposed or running.")
    found = _new(db, world, player, seasons)
    found.agreed = {player.id: _clean_stops(stop_on)}
    config = {k: v for k, v in (world.world_config or {}).items() if k != RHYTHM}
    if play_between:
        config[RHYTHM] = {"play": play_between, "skip": seasons, "proposer": player.id, "next": None}
    world.world_config = config
    db.flush()
    return found


def _new(db: Session, world: WorldDB, player: PlayerDB, seasons: int) -> SeasonSkipDB:
    today = world.current_game_date
    until = _until(today, seasons)
    found = SeasonSkipDB(world_id=world.id, proposed_by=player.id, seasons=seasons, from_date=today, until_date=until,
                         days_total=_days(today, until), agreed={}, status="proposed", chapters=[], started_with={},
                         stop_details={}, days_done=0)
    db.add(found)
    db.flush()
    return found


def missing(db: Session, skip: SeasonSkipDB) -> List[PlayerDB]:
    """Who hasn't agreed yet."""
    return [p for p in catch_up.seats(db, skip.world_id) if p.id not in (skip.agreed or {})]


def agree(db: Session, skip: SeasonSkipDB, player: PlayerDB, stop_on: Optional[List[str]] = None) -> bool:
    """One owner's yes. True when that was the last one needed."""
    if skip.status != "proposed":
        raise SkipError("That skip isn't waiting for anyone.")
    if player.id not in {p.id for p in catch_up.seats(db, skip.world_id)}:
        raise SkipError("Only someone who runs a promotion here has a say in this.")
    skip.agreed = {**(skip.agreed or {}), player.id: _clean_stops(stop_on)}
    db.flush()
    return not missing(db, skip)


def decline(db: Session, skip: SeasonSkipDB, player: PlayerDB) -> None:
    """One no is enough: nobody's franchise is skipped without them. It ends the rhythm too."""
    if skip.status != "proposed":
        raise SkipError("That skip isn't waiting for anyone.")
    skip.status, skip.stop_reason = "canceled", f"{_name(db, player.id)} said no."
    skip.finished_at = datetime.now(timezone.utc)
    world = db.get(WorldDB, skip.world_id)
    world.world_config = {k: v for k, v in (world.world_config or {}).items() if k != RHYTHM}
    db.flush()


def begin(db: Session, world: WorldDB, skip: SeasonSkipDB) -> int:
    """Checkpoint the world and hand every franchise to its autopilot. Returns the days to run."""
    from game_service import snapshot_service
    if skip.status != "proposed" or missing(db, skip):
        raise SkipError("Not everyone has agreed yet.")
    today = world.current_game_date
    if today >= skip.until_date:
        skip.status, skip.stop_reason = "canceled", "The season it was heading for has already started."
        db.flush()
        raise SkipError(skip.stop_reason)
    # In the checkpoint itself this skip is over, so going back doesn't find it half started.
    skip.status, skip.stop_reason = "canceled", "The world went back to before this skip."
    db.flush()
    try:
        saved = snapshot_service.save_snapshot(
            db, world.id, name=f"Before skipping to {skip.until_date[:4]}", snapshot_type="auto",
            description="Saved before the franchises ran themselves.")
    except snapshot_service.SnapshotLimitError as exc:
        skip.status, skip.stop_reason = "proposed", None
        db.flush()
        raise SkipError(f"{exc} A skip saves one first, so you can go back.") from exc
    skip.snapshot_id, skip.stop_reason = saved.id, None
    skip.from_date, skip.days_total, skip.days_done, skip.status = today, _days(today, skip.until_date), 0, "running"
    skip.started_with = {}
    for player in catch_up.seats(db, world.id):
        fed = db.get(GameFederationDB, player.federation_id)
        autopilot.cover(db, world, fed, skip.days_total)
        skip.started_with = {**skip.started_with, fed.id: catch_up.standing(db, fed)}
    db.flush()
    return skip.days_total


def left(skip: SeasonSkipDB) -> int:
    return max(0, skip.days_total - (skip.days_done or 0))


def _season_start(skip: SeasonSkipDB) -> str:
    """The day the chapter being written began."""
    return ledger.after(skip.chapters[-1]["end"], 1) if skip.chapters else ledger.after(skip.from_date, 1)


def _write_chapter(db: Session, world: WorldDB, skip: SeasonSkipDB, end: str) -> None:
    start = _season_start(skip)
    if start > end:
        return
    skip.chapters = [*skip.chapters, catch_up.chapter(db, world, skip.started_with or {}, start, end)]
    skip.started_with = {p.federation_id: catch_up.standing(db, db.get(GameFederationDB, p.federation_id))
                         for p in catch_up.seats(db, world.id)}


def _why_stop(db: Session, world: WorldDB, skip: SeasonSkipDB, player: PlayerDB, stop_on: List[str]) -> Optional[str]:
    fed = db.get(GameFederationDB, player.federation_id)
    if "broke" in stop_on and (fed.budget or 0) < 0:
        return f"The money ran out: {fed.name} is ${-fed.budget:,.0f} in debt."
    first = skip.chapters[0]["private"].get(fed.id, {}).get("prestige") if skip.chapters else None
    started = first[0] if first else (skip.started_with or {}).get(fed.id, {}).get("prestige", 0)
    if "prestige_falls" in stop_on and (fed.prestige or 0) <= started - PRESTIGE_FALL:
        return f"Prestige fell from {started} to {fed.prestige}."
    if "my_call" in stop_on:
        calls = ledger.waiting(db, fed.id)
        if calls:
            return f"Your call: {calls[0].headline}"
    if "star_leaves" in stop_on:
        row = guidance_service.row(db, fed.id)
        guidance = guidance_service.merged(row.guidance if row else None)
        wanted = set(guidance["protect"]) | set(guidance["build_around"])
        before = set(((skip.started_with or {}).get(fed.id) or {}).get("roster") or {})
        if wanted & before:
            here = {w for (w,) in db.query(ContractDB.wrestler_id).filter(
                ContractDB.federation_id == fed.id, ContractDB.status.in_(("active", "loaned")))}
            for wrestler_id in sorted((wanted & before) - here):
                return f"{db.get(GameWrestlerDB, wrestler_id).name} left the promotion."
    return None


def after_day(db: Session, skip_id: str) -> Optional[str]:
    """Called after each day. Writes the season's chapter as it ends. Returns why to stop, in words for everyone."""
    skip = db.get(SeasonSkipDB, skip_id)
    world = db.get(WorldDB, skip.world_id)
    skip.days_done = (skip.days_done or 0) + 1
    today = world.current_game_date
    if today.endswith("-01-01"):
        _write_chapter(db, world, skip, ledger.after(today, -1))
    if left(skip) == 0:
        return None
    details = {}
    for player in catch_up.seats(db, world.id):
        stop_on = ((skip.agreed or {}).get(player.id) or {}).get("stop_on") or []
        why = _why_stop(db, world, skip, player, stop_on)
        if why:
            details[player.federation_id] = why
    if not details:
        return None
    skip.stop_details = details
    names = " and ".join(db.get(GameFederationDB, f).name for f in details)
    return f"{names} need{'s' if len(details) == 1 else ''} an owner's decision."


def finish(db: Session, skip_id: str, job_status: str, note: Optional[str]) -> None:
    """The days are over: hand the franchises back and close the last chapter."""
    skip = db.get(SeasonSkipDB, skip_id)
    if skip is None or skip.status != "running":
        return
    world = db.get(WorldDB, skip.world_id)
    if not world.current_game_date.endswith("-01-01"):
        _write_chapter(db, world, skip, world.current_game_date)
    skip.status = "done" if left(skip) == 0 else "failed" if job_status == "failed" else "stopped"
    skip.stop_reason = note or {"done": None, "failed": "Something went wrong partway. The days before it were kept.",
                                "stopped": "It was stopped by hand."}[skip.status]
    skip.finished_at = datetime.now(timezone.utc)
    for player in catch_up.seats(db, world.id):
        row = guidance_service.row(db, player.federation_id)
        if row is not None:
            guidance_service.remember(row, cover_until=None)
    rhythm = (world.world_config or {}).get(RHYTHM)
    if rhythm and skip.status == "done":
        following = f"{int(world.current_game_date[:4]) + rhythm['play']:04d}-01-01"
        world.world_config = {**world.world_config, RHYTHM: {**rhythm, "next": following}}
    db.flush()


def rhythm_day(db: Session, world: WorldDB) -> Optional[SeasonSkipDB]:
    """On the morning a rhythm's next skip is due, propose it. Everyone still has to agree."""
    rhythm = (world.world_config or {}).get(RHYTHM)
    if not rhythm or not rhythm.get("next") or world.current_game_date < rhythm["next"] \
            or open_skip(db, world.id) is not None:
        return None
    proposer = db.get(PlayerDB, rhythm.get("proposer"))
    if proposer is None or not proposer.is_active or not proposer.federation_id:
        proposer = next(iter(catch_up.seats(db, world.id)), None)
    world.world_config = {**world.world_config, RHYTHM: {**rhythm, "next": None}}
    return _new(db, world, proposer, rhythm["skip"]) if proposer is not None else None


# -- reading it --------------------------------------------------------------

def _serialize(db: Session, skip: SeasonSkipDB, viewer: PlayerDB) -> Dict[str, Any]:
    from game_service import advance_jobs
    mine = viewer.federation_id
    job = advance_jobs.current(skip.world_id)
    running = job is not None and job.skip_id == skip.id and job.status == advance_jobs.RUNNING
    return {
        "id": skip.id, "status": skip.status, "seasons": skip.seasons, "from_date": skip.from_date,
        "until_date": skip.until_date, "days_total": skip.days_total, "days_done": skip.days_done or 0,
        "proposed_by": _name(db, skip.proposed_by), "yours": skip.proposed_by == viewer.id,
        # A server that restarted partway leaves the row running with nobody running it.
        "paused": skip.status == "running" and not running,
        "you_agreed": viewer.id in (skip.agreed or {}),
        "waiting_for": [_name(db, p.id) for p in missing(db, skip)] if skip.status == "proposed" else [],
        "stop_reason": skip.stop_reason, "stop_detail": (skip.stop_details or {}).get(mine),
        "snapshot_id": skip.snapshot_id,
        "chapters": [{**{k: v for k, v in c.items() if k != "private"}, "yours": (c.get("private") or {}).get(mine)}
                     for c in skip.chapters or []],
    }


def view(db: Session, world: WorldDB, viewer: PlayerDB) -> Dict[str, Any]:
    """The skip under way or waiting, and the last one finished, as this player may see them."""
    now = open_skip(db, world.id)
    last = db.query(SeasonSkipDB).filter(
        SeasonSkipDB.world_id == world.id, SeasonSkipDB.status.in_(("done", "stopped", "failed"))).order_by(
        SeasonSkipDB.finished_at.desc()).first()
    rhythm = (world.world_config or {}).get(RHYTHM)
    return {
        "today": world.current_game_date, "can_propose": bool(viewer.federation_id) and now is None,
        "shared": bool(world.is_multiplayer), "max_seasons": MAX_SEASONS, "stops": STOPS,
        "rhythm": {k: rhythm[k] for k in ("play", "skip", "next")} if rhythm else None,
        "current": _serialize(db, now, viewer) if now is not None else None,
        "last": _serialize(db, last, viewer) if last is not None else None,
    }
