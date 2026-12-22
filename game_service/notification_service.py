"""Alerts for players: kept in the bell inbox, and sent as browser push when set up.

Game code calls :func:`notify` (one user) or :func:`notify_players` (the
players behind federations or wrestlers). That only writes a row, so it is
cheap and safe inside a tick. :func:`deliver_pending` sends push for new rows
later, from the background watcher.

Push needs three things on the server: the ``pywebpush`` package and the
``LLMFED_VAPID_PUBLIC_KEY`` / ``LLMFED_VAPID_PRIVATE_KEY`` settings (with
``LLMFED_VAPID_SUBJECT``, a mailto: or https: address for the push services).
Without them the bell inbox still works and nothing is sent. Web push is
free; there is no email here.
"""

from __future__ import annotations

import inspect

import json
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional

from sqlalchemy import or_, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from models.core_models import PlayerDB, WorldDB
from models.notification_models import NotificationDB, NotificationPrefsDB, PushSubscriptionDB

logger = logging.getLogger(__name__)

# Kinds a player can switch off one by one.
KINDS: Dict[str, str] = {
    "deadline": "The league clock is about to move your world",
    "autopilot": "Autopilot covered for you when the world moved",
    "request": "New Locker Room requests",
    "offer": "Rival offers and contract offers",
    "deal": "Deals proposed by another promoter",
    "answer": "Your booker answered a request",
    "follow": "News about wrestlers you follow",
}

# How long before a league clock deadline the reminder goes out. A fast clock
# gets it halfway through the wait instead.
DEADLINE_LEAD = timedelta(hours=2)
# Push is only worth sending for fresh alerts.
PUSH_MAX_AGE = timedelta(hours=12)
INBOX_SIZE = 30
KEEP_DAYS = 30

PROMOTER = "/promoter"
LOCKER_ROOM = "/promoter/locker-room"
TALENT = "/promoter/talent-offers"
WORLD = "/promoter/world"
WRESTLER = "/wrestler"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _naive(value: datetime) -> datetime:
    return value.replace(tzinfo=None) if value.tzinfo else value


# -- preferences ---------------------------------------------------------------

async def prefs(db: AsyncSession, user_id: str) -> Dict[str, bool]:
    row = await db.get(NotificationPrefsDB, user_id)
    saved = (row.kinds if row is not None else None) or {}
    return {kind: bool(saved.get(kind, True)) for kind in KINDS}


async def set_prefs(db: AsyncSession, user_id: str, kinds: Dict[str, Any]) -> Dict[str, bool]:
    unknown = set(kinds) - set(KINDS)
    if unknown:
        raise ValueError(f"Unknown alert kinds: {', '.join(sorted(unknown))}")
    current = await prefs(db, user_id)
    current.update({kind: bool(value) for kind, value in kinds.items()})
    row = await db.get(NotificationPrefsDB, user_id)
    if row is None:
        db.add(NotificationPrefsDB(user_id=user_id, kinds=current))
    else:
        row.kinds = current
    await db.flush()
    return current


# -- writing alerts -----------------------------------------------------------

async def notify(db: AsyncSession, user_id: str, kind: str, title: str, body: str = "", *,
           world_id: Optional[str] = None, link: Optional[str] = None,
           key: Optional[str] = None) -> Optional[NotificationDB]:
    """Write one alert. Returns None when the user switched this kind off or ``key`` was used before."""
    if kind not in KINDS:
        raise ValueError(f"Unknown alert kind: {kind}")
    if not user_id or not (await prefs(db, user_id))[kind]:
        return None
    if key and (await db.execute(select(NotificationDB.id).filter_by(user_id=user_id, dedupe_key=key))).first():
        return None
    row = NotificationDB(user_id=user_id, world_id=world_id, kind=kind, title=title[:120],
                         body=(body or "")[:1000], link=link, dedupe_key=key)
    db.add(row)
    await db.flush()
    return row


async def _users(db: AsyncSession, world_id: str, federation_ids: Iterable[Optional[str]],
           wrestler_ids: Iterable[Optional[str]]) -> List[str]:
    filters = []
    feds = [f for f in federation_ids if f]
    wrestlers = [w for w in wrestler_ids if w]
    if feds:
        filters.append(PlayerDB.federation_id.in_(feds))
    if wrestlers:
        filters.append(PlayerDB.wrestler_id.in_(wrestlers))
    if not filters:
        return []
    rows = list((await db.execute(select(PlayerDB.user_id).where(PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), or_(*filters)).order_by(PlayerDB.user_id))).all())
    return list(dict.fromkeys(user_id for (user_id,) in rows))


async def notify_players(db: AsyncSession, world_id: str, kind: str, title: str, body: str = "", *,
                   federation_ids: Iterable[Optional[str]] = (), wrestler_ids: Iterable[Optional[str]] = (),
                   link: Optional[str] = None, key: Optional[str] = None) -> List[NotificationDB]:
    """Alert the players who run these federations or play these wrestlers. AI sides get nothing."""
    made = []
    for user_id in await _users(db, world_id, federation_ids, wrestler_ids):
        row = await notify(db, user_id, kind, title, body, world_id=world_id, link=link,
                     key=f"{key}:{user_id}" if key else None)
        if row is not None:
            made.append(row)
    return made


async def safely(fn: Callable[..., Any], *args, **kwargs) -> Any:
    """Run an alert hook without letting a failure break the game step it rides on."""
    try:
        res = fn(*args, **kwargs)
        if inspect.isawaitable(res):
            return await res
        return res
    except Exception:
        logger.warning("Could not write an alert", exc_info=True)
        return None


# -- the inbox -----------------------------------------------------------------

def serialize(row: NotificationDB) -> Dict[str, Any]:
    return {
        "id": row.id,
        "kind": row.kind,
        "title": row.title,
        "body": row.body,
        "link": row.link,
        "world_id": row.world_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "read": row.read_at is not None,
    }


async def inbox(db: AsyncSession, user_id: str, limit: int = INBOX_SIZE) -> Dict[str, Any]:
    rows = list((await db.scalars(select(NotificationDB).filter_by(user_id=user_id).order_by(NotificationDB.created_at.desc(), NotificationDB.id.desc()).limit(limit))).all())
    unread = (await db.scalar(select(func.count()).select_from(select(NotificationDB.id).where(NotificationDB.user_id == user_id, NotificationDB.read_at.is_(None)).subquery())) or 0)
    return {"unread": unread, "items": [serialize(row) for row in rows]}


async def mark_read(db: AsyncSession, user_id: str, ids: Optional[List[str]] = None) -> int:
    stmt = select(NotificationDB).where(
        NotificationDB.user_id == user_id, NotificationDB.read_at.is_(None),
    )
    if ids is not None:
        stmt = stmt.where(NotificationDB.id.in_(ids))
    now = _naive(_now())
    count = 0
    for row in (await db.scalars(stmt)).all():
        row.read_at = now
        count += 1
    await db.flush()
    return count


# -- push -------------------------------------------------------------------------

def vapid_public_key() -> Optional[str]:
    return (os.getenv("LLMFED_VAPID_PUBLIC_KEY") or "").strip() or None


def _vapid_private_key() -> Optional[str]:
    return (os.getenv("LLMFED_VAPID_PRIVATE_KEY") or "").strip() or None


def _vapid_subject() -> str:
    return (os.getenv("LLMFED_VAPID_SUBJECT") or "").strip() or "mailto:admin@localhost"


def _sender() -> Optional[Callable[..., Any]]:
    try:
        from pywebpush import webpush
    except ImportError:
        return None
    return webpush


def push_ready() -> bool:
    """Can this server send browser push? (Keys set and pywebpush installed.)"""
    return bool(vapid_public_key() and _vapid_private_key() and _sender() is not None)


async def subscribe(db: AsyncSession, user_id: str, endpoint: str, p256dh: str, auth: str) -> PushSubscriptionDB:
    endpoint = (endpoint or "").strip()
    if not endpoint.startswith("https://"):
        raise ValueError("A push endpoint must be an https address")
    if not p256dh or not auth:
        raise ValueError("A push subscription needs its p256dh and auth keys")
    row = (await db.scalars(select(PushSubscriptionDB).filter_by(endpoint=endpoint))).first()
    if row is None:
        row = PushSubscriptionDB(user_id=user_id, endpoint=endpoint, p256dh=p256dh, auth=auth)
        db.add(row)
    else:  # the same browser signed in as someone else, or new keys
        row.user_id, row.p256dh, row.auth = user_id, p256dh, auth
    await db.flush()
    return row


async def unsubscribe(db: AsyncSession, user_id: str, endpoint: str) -> bool:
    row = (await db.scalars(select(PushSubscriptionDB).filter_by(user_id=user_id, endpoint=(endpoint or "").strip()))).first()
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    return True


async def subscription_count(db: AsyncSession, user_id: str) -> int:
    return (await db.scalar(select(func.count()).select_from(select(PushSubscriptionDB.id).filter_by(user_id=user_id).subquery())) or 0)


def _status_code(exc: Exception) -> Optional[int]:
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None)


def _payload(row: NotificationDB) -> str:
    return json.dumps({"title": row.title, "body": row.body, "url": row.link or "/", "tag": row.kind})


async def deliver_pending(db: AsyncSession, now: Optional[datetime] = None) -> Dict[str, int]:
    """Send push for alerts not looked at yet. Returns counts by outcome. The caller commits."""
    now = now or _now()
    counts = {"sent": 0, "none": 0, "off": 0, "failed": 0}
    pending = list((await db.scalars(select(NotificationDB).where(NotificationDB.push_state.is_(None)).order_by(NotificationDB.created_at, NotificationDB.id).limit(200))).all())
    if not pending:
        return counts
    send = _sender() if push_ready() else None
    oldest = _naive(now - PUSH_MAX_AGE)
    for row in pending:
        if send is None or (row.created_at is not None and _naive(row.created_at) < oldest):
            row.push_state = "off"
            counts["off"] += 1
            continue
        subs = list((await db.scalars(select(PushSubscriptionDB).filter_by(user_id=row.user_id))).all())
        if not subs:
            row.push_state = "none"
            counts["none"] += 1
            continue
        reached = False
        for sub in subs:
            try:
                send(
                    subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                    data=_payload(row),
                    vapid_private_key=_vapid_private_key(),
                    vapid_claims={"sub": _vapid_subject()},
                    ttl=3600,
                )
                reached = True
            except Exception as exc:
                if _status_code(exc) in (404, 410):  # the browser dropped this subscription
                    await db.delete(sub)
                else:
                    logger.warning("Push to a browser failed: %s", exc)
        row.push_state = "sent" if reached else "failed"
        counts["sent" if reached else "failed"] += 1
    cutoff = _naive(now - timedelta(days=KEEP_DAYS))
    (await db.execute(delete(NotificationDB).where(NotificationDB.created_at < cutoff).execution_options(synchronize_session=False))).rowcount
    await db.flush()
    return counts


# -- league clock reminders ---------------------------------------------------

async def deadline_reminders(db: AsyncSession, now: Optional[datetime] = None) -> int:
    """Remind promoters who haven't marked ready that the league clock moves soon.

    One reminder per deadline per promoter, sent when the deadline is two hours
    away (or halfway through the wait, on a clock faster than four hours).
    """
    from game_service import league_clock, turn_service

    now = now or _now()
    sent = 0
    for world in list((await db.scalars(select(WorldDB).where(WorldDB.is_active, WorldDB.is_multiplayer.is_(True)))).all()):
        current = league_clock.settings(world)
        if not current["on"] or not current["next_at"]:
            continue
        deadline = league_clock._parse(current["next_at"])
        lead = min(DEADLINE_LEAD, timedelta(hours=current["every_hours"]) / 2)
        if deadline is None or not (deadline - lead <= now < deadline):
            continue
        ready = await turn_service.ready_players(db, world) if turn_service.tick_mode(world) == turn_service.READY else {}
        minutes = max(1, int((deadline - now).total_seconds() // 60))
        when = f"{minutes // 60} hours" if minutes >= 120 else ("1 hour" if minutes >= 60 else f"{minutes} minutes")
        for player in await turn_service.voters(db, world.id):
            if not player.federation_id or player.id in ready:
                continue
            row = await notify(
                db, player.user_id, "deadline",
                f"{world.name}: the world moves in {when}",
                f"The league clock moves {current['days']} days at the deadline. Book your show and "
                "mark ready, or autopilot will cover for you.",
                world_id=world.id, link=WORLD, key=f"deadline:{world.id}:{current['next_at']}",
            )
            sent += row is not None
    await db.flush()
    return sent


async def autopilot_covered(db: AsyncSession, world: WorldDB, done: Dict[str, List[str]]) -> None:
    """After the league clock moved the world: tell each promoter autopilot covered what it did."""
    for federation_id, lines in done.items():
        if not lines:
            continue
        await notify_players(
            db, world.id, "autopilot", f"{world.name} moved on without you",
            f"Autopilot did {len(lines)} thing{'s' if len(lines) != 1 else ''} for you, such as: {lines[0]}",
            federation_ids=[federation_id], link=PROMOTER,
            key=f"autopilot:{world.id}:{world.current_tick}:{federation_id}",
        )
