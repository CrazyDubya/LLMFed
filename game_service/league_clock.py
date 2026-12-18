"""League clock: a shared world that moves on by itself at a real-time deadline.

A ready check stops for one absent player. With the league clock on, the host
picks how often the world moves (``every_hours`` of real time) and how far
(``days`` of game time). When the deadline passes and nobody has moved the
world, it moves anyway. Whenever the world moves sooner (everyone was ready,
or the host advanced it), the clock starts again from then.

Before the world moves at a deadline, autopilot covers each promoter who has
not marked themselves ready for this step:

- an empty card on one of their upcoming shows inside the step is filled by
  Draft my card (the NPC booker, offline, no AI spend) and booked through the
  ordinary booking checks;
- Locker Room requests still waiting on them get the NPC booker's answer.

Autopilot never signs or releases anyone, never spends from the promotion's
budget beyond what a booked show costs anyway, and writes a line for each
thing it did, which the away digest shows as "Done for you".

Settings live in ``world_config["league_clock"]``::

    {"on": true, "every_hours": 24, "days": 7, "next_at": "2026-12-16T04:00:00+00:00"}
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional


from game_service import turn_service
from models.core_models import PlayerDB, WorldDB, WorldStateDB
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

KEY = "league_clock"
LOG_KEY = "autopilot_log"
DEFAULT_EVERY_HOURS = 24
DEFAULT_DAYS = 7
MIN_EVERY_HOURS, MAX_EVERY_HOURS = 1, 168
MIN_DAYS, MAX_DAYS = 1, 30
# Lines kept in the autopilot log, newest last.
MAX_LOG = 200


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        when = datetime.fromisoformat(value)
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def settings(world: WorldDB) -> Dict[str, Any]:
    raw = (world.world_config or {}).get(KEY) or {}
    if not isinstance(raw, dict):
        raw = {}
    every = raw.get("every_hours", DEFAULT_EVERY_HOURS)
    days = raw.get("days", DEFAULT_DAYS)
    return {
        "on": bool(raw.get("on")) and turn_service.is_shared(world),
        "every_hours": every if isinstance(every, int) and MIN_EVERY_HOURS <= every <= MAX_EVERY_HOURS
        else DEFAULT_EVERY_HOURS,
        "days": days if isinstance(days, int) and MIN_DAYS <= days <= MAX_DAYS else DEFAULT_DAYS,
        "next_at": raw.get("next_at") if _parse(raw.get("next_at")) else None,
    }


def is_on(world: WorldDB) -> bool:
    return settings(world)["on"]


def _store(world: WorldDB, value: Dict[str, Any]) -> None:
    world.world_config = {**(world.world_config or {}), KEY: value}


def configure(world: WorldDB, *, on: bool, every_hours: int = DEFAULT_EVERY_HOURS,
              days: int = DEFAULT_DAYS, now: Optional[datetime] = None) -> Dict[str, Any]:
    """Turn the clock on or off. Turning it on (or changing its pace) starts the wait from now."""
    if not turn_service.is_shared(world):
        raise ValueError("The league clock is for shared worlds.")
    if not MIN_EVERY_HOURS <= every_hours <= MAX_EVERY_HOURS:
        raise ValueError(f"every_hours must be {MIN_EVERY_HOURS}-{MAX_EVERY_HOURS}")
    if not MIN_DAYS <= days <= MAX_DAYS:
        raise ValueError(f"days must be {MIN_DAYS}-{MAX_DAYS}")
    now = now or _now()
    value = {"on": bool(on), "every_hours": every_hours, "days": days,
             "next_at": (now + timedelta(hours=every_hours)).isoformat() if on else None}
    _store(world, value)
    return settings(world)


def restart(world: WorldDB, now: Optional[datetime] = None) -> None:
    """The world just moved: the next deadline is a full wait from now."""
    current = settings(world)
    if not current["on"]:
        return
    now = now or _now()
    _store(world, {**current, "next_at": (now + timedelta(hours=current["every_hours"])).isoformat()})


def due(world: WorldDB, now: Optional[datetime] = None) -> bool:
    current = settings(world)
    if not current["on"]:
        return False
    deadline = _parse(current["next_at"])
    return deadline is None or (now or _now()) >= deadline


def status(world: WorldDB, now: Optional[datetime] = None) -> Dict[str, Any]:
    current = settings(world)
    deadline = _parse(current["next_at"]) if current["on"] else None
    seconds = max(0, int((deadline - (now or _now())).total_seconds())) if deadline else None
    return {**current, "seconds_left": seconds}


# -- autopilot ---------------------------------------------------------------

async def _log(db: AsyncSession, world: WorldDB, entries: List[Dict[str, Any]]) -> None:
    if not entries:
        return
    row = (await db.scalars(select(WorldStateDB).filter_by(world_id=world.id, key=LOG_KEY))).first()
    old = list(row.value) if row is not None and isinstance(row.value, list) else []
    value = (old + entries)[-MAX_LOG:]
    if row is None:
        db.add(WorldStateDB(world_id=world.id, key=LOG_KEY, value=value))
    else:
        row.value = value


async def log_lines(db: AsyncSession, world_id: str, federation_id: str, since_tick: int, until_tick: int) -> List[str]:
    """What autopilot did for one promotion between two ticks (since exclusive)."""
    row = (await db.scalars(select(WorldStateDB).filter_by(world_id=world_id, key=LOG_KEY))).first()
    if row is None or not isinstance(row.value, list):
        return []
    return [
        str(e.get("line")) for e in row.value
        if isinstance(e, dict) and e.get("federation_id") == federation_id
        and isinstance(e.get("tick"), int) and since_tick <= e["tick"] < until_tick
    ]


def _date_plus(date: str, days: int) -> str:
    return (datetime.strptime(date, "%Y-%m-%d") + timedelta(days=days)).strftime("%Y-%m-%d")


async def _covered(db: AsyncSession, world: WorldDB) -> List[PlayerDB]:
    """Promoters autopilot covers this step: everyone who hasn't marked ready."""
    ready = await turn_service.ready_players(db, world) if turn_service.tick_mode(world) == turn_service.READY else {}
    return [p for p in await turn_service.voters(db, world.id) if p.federation_id and p.id not in ready]


async def _fill_cards(db: AsyncSession, world: WorldDB, federation_id: str, until: str) -> List[str]:
    from game_service import card_draft_service
    from models.game_models import ShowDB, ShowSegmentDB

    lines = []
    shows = list((await db.scalars(select(ShowDB).where(ShowDB.world_id == world.id, ShowDB.federation_id == federation_id, ShowDB.is_completed.is_(False), ShowDB.is_canceled.is_(False), ShowDB.game_date >= world.current_game_date, ShowDB.game_date <= until).order_by(ShowDB.game_date, ShowDB.id))).all())
    for show in shows:
        if (await db.scalar(select(func.count()).select_from(ShowSegmentDB).where(ShowSegmentDB.show_id == show.id)) or 0):
            continue
        try:
            proposal = await card_draft_service.draft(db, show)
            segments = [_bookable(s) for s in proposal["segments"]]
            if not segments:
                continue
            await card_draft_service.book(db, show, segments)
        except card_draft_service.DraftError as exc:
            lines.append(f"Couldn't fill the card for {show.name} ({show.game_date}): {exc}")
            continue
        lines.append(f"Booked {show.name} ({show.game_date}): {len(segments)} segments from Draft my card")
    return lines


def _bookable(entry: Dict[str, Any]) -> Dict[str, Any]:
    if entry["kind"] == "promo":
        return {"kind": "promo", "wrestler_id": entry["wrestler_id"]}
    return {
        "kind": "match",
        "participant_ids": [p["id"] for p in entry["participants"]],
        "match_type": entry.get("match_type"),
        "stipulation": entry.get("stipulation"),
        "is_title_match": entry.get("is_title_match"),
        "championship_id": entry.get("championship_id"),
        "planned_winner_id": entry.get("planned_winner_id"),
        "planned_finish": entry.get("planned_finish"),
        "request_id": entry.get("request_id"),
    }


async def _answer_requests(db: AsyncSession, world: WorldDB, federation_id: str) -> List[str]:
    from game_service import intent_service
    from models.intent_models import WrestlerIntentDB

    lines = []
    pending = list((await db.scalars(select(WrestlerIntentDB).where(WrestlerIntentDB.world_id == world.id, WrestlerIntentDB.federation_id == federation_id, WrestlerIntentDB.status == "pending").order_by(WrestlerIntentDB.created_date, WrestlerIntentDB.id))).all())
    for intent in pending:
        decision, _score, note = await intent_service.evaluate_intent(db, intent)
        try:
            await intent_service.resolve_intent(db, intent, decision, world.current_game_date,
                                          note=f"Autopilot: {note}")
        except ValueError:
            continue
        verb = "Granted" if decision == "grant" else "Turned down"
        lines.append(f"{verb}: {await intent_service.describe(db, intent)}")
    return lines


async def autopilot(db: AsyncSession, world: WorldDB, days: int) -> Dict[str, List[str]]:
    """Cover absent promoters for the next ``days``. Returns federation_id -> lines."""
    until = _date_plus(world.current_game_date, days)
    done: Dict[str, List[str]] = {}
    entries = []
    for player in await _covered(db, world):
        lines = await _answer_requests(db, world, player.federation_id)
        lines += await _fill_cards(db, world, player.federation_id, until)
        if lines:
            done[player.federation_id] = lines
            entries += [{"tick": world.current_tick or 0, "federation_id": player.federation_id, "line": line}
                        for line in lines]
    await _log(db, world, entries)
    await db.flush()
    return done


async def run_deadline(db: AsyncSession, world: WorldDB, now: Optional[datetime] = None) -> Optional[dict]:
    """If the deadline has passed: autopilot, then move the world. Returns the tick result or None.

    The caller holds the world lock and commits.
    """
    from game_service import llm_policy
    from game_service.world_ticker import WorldTicker

    if not due(world, now):
        return None
    days = settings(world)["days"]
    done = await autopilot(db, world, days)
    from game_service import notification_service
    await notification_service.safely(notification_service.autopilot_covered, db, world, done)
    with llm_policy.as_world():
        result = await WorldTicker(db, world.id).tick(days)
    await db.refresh(world)
    restart(world, now)
    return result


async def run_locked(db: AsyncSession, world: WorldDB, now: Optional[datetime] = None) -> Optional[dict]:
    """Run the deadline under the world lock, unless a background advance has the world.

    Commits on success, rolls back and re-raises on failure.
    """
    from game_service import advance_jobs
    from game_service.snapshot_service import get_world_lock

    if not due(world, now):
        return None
    async with get_world_lock(world.id):
        if advance_jobs.is_busy(world.id):
            return None
        await db.refresh(world)
        try:
            result = await run_deadline(db, world, now)
            await db.commit()
        except Exception:
            await db.rollback()
            raise
    return result


async def run_due(db: AsyncSession, now: Optional[datetime] = None) -> Dict[str, dict]:
    """Every shared world whose deadline has passed moves on. Returns world_id -> tick result."""
    import logging

    results: Dict[str, dict] = {}
    worlds = list((await db.scalars(select(WorldDB).where(WorldDB.is_active, WorldDB.is_multiplayer.is_(True)))).all())
    for world in worlds:
        if not due(world, now):
            continue
        try:
            result = await run_locked(db, world, now)
        except Exception:
            logging.getLogger(__name__).exception("League clock failed for world %s", world.id)
            continue
        if result is not None:
            results[world.id] = result
    return results
