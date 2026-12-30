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

import ipaddress
import json
import logging
import os
import socket
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
from urllib.parse import urlparse

from sqlalchemy import event, or_
from sqlalchemy.orm import Session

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
    "record": "One of your wrestlers is close to a record",
    "milestone": "One of your wrestlers reached a career milestone",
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

def prefs(db: Session, user_id: str) -> Dict[str, bool]:
    row = db.get(NotificationPrefsDB, user_id)
    saved = (row.kinds if row is not None else None) or {}
    return {kind: bool(saved.get(kind, True)) for kind in KINDS}


def set_prefs(db: Session, user_id: str, kinds: Dict[str, Any]) -> Dict[str, bool]:
    unknown = set(kinds) - set(KINDS)
    if unknown:
        raise ValueError(f"Unknown alert kinds: {', '.join(sorted(unknown))}")
    current = prefs(db, user_id)
    current.update({kind: bool(value) for kind, value in kinds.items()})
    row = db.get(NotificationPrefsDB, user_id)
    if row is None:
        db.add(NotificationPrefsDB(user_id=user_id, kinds=current))
    else:
        row.kinds = current
    db.flush()
    return current


# -- writing alerts -----------------------------------------------------------

_PENDING_ALERTS_KEY = "_pending_ws_alerts"
_HOOKED_KEY = "_ws_alert_hooks_attached"


def _dispatch_committed_alerts(session: Session) -> None:
    pending = session.info.pop(_PENDING_ALERTS_KEY, None)
    if not pending:
        return
    try:
        from api_gateway.websocket_hub import schedule_user_alert
    except Exception:
        return
    for user_id, item in pending:
        schedule_user_alert(user_id, item)


def _clear_pending_alerts(session: Session) -> None:
    session.info.pop(_PENDING_ALERTS_KEY, None)


def _queue_alert_push(db: Session, row: NotificationDB) -> None:
    if not db.info.get(_HOOKED_KEY):
        event.listen(db, "after_commit", _dispatch_committed_alerts)
        event.listen(db, "after_rollback", _clear_pending_alerts)
        db.info[_HOOKED_KEY] = True
    db.info.setdefault(_PENDING_ALERTS_KEY, []).append((row.user_id, serialize(row)))


def notify(db: Session, user_id: str, kind: str, title: str, body: str = "", *,
           world_id: Optional[str] = None, link: Optional[str] = None,
           key: Optional[str] = None) -> Optional[NotificationDB]:
    """Write one alert. Returns None when the user switched this kind off or ``key`` was used before."""
    if kind not in KINDS:
        raise ValueError(f"Unknown alert kind: {kind}")
    if not user_id or not prefs(db, user_id)[kind]:
        return None
    if key and db.query(NotificationDB.id).filter_by(user_id=user_id, dedupe_key=key).first():
        return None
    row = NotificationDB(user_id=user_id, world_id=world_id, kind=kind, title=title[:120],
                         body=(body or "")[:1000], link=link, dedupe_key=key)
    db.add(row)
    db.flush()
    _queue_alert_push(db, row)
    return row


def _users(db: Session, world_id: str, federation_ids: Iterable[Optional[str]],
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
    rows = db.query(PlayerDB.user_id).filter(
        PlayerDB.world_id == world_id, PlayerDB.is_active.is_(True), or_(*filters),
    ).order_by(PlayerDB.user_id).all()
    return list(dict.fromkeys(user_id for (user_id,) in rows))


def notify_players(db: Session, world_id: str, kind: str, title: str, body: str = "", *,
                   federation_ids: Iterable[Optional[str]] = (), wrestler_ids: Iterable[Optional[str]] = (),
                   link: Optional[str] = None, key: Optional[str] = None) -> List[NotificationDB]:
    """Alert the players who run these federations or play these wrestlers. AI sides get nothing."""
    made = []
    for user_id in _users(db, world_id, federation_ids, wrestler_ids):
        row = notify(db, user_id, kind, title, body, world_id=world_id, link=link,
                     key=f"{key}:{user_id}" if key else None)
        if row is not None:
            made.append(row)
    return made


def safely(fn: Callable[..., Any], *args, **kwargs) -> Any:
    """Run an alert hook without letting a failure break the game step it rides on."""
    try:
        return fn(*args, **kwargs)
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


def inbox(db: Session, user_id: str, limit: int = INBOX_SIZE) -> Dict[str, Any]:
    rows = db.query(NotificationDB).filter_by(user_id=user_id).order_by(
        NotificationDB.created_at.desc(), NotificationDB.id.desc(),
    ).limit(limit).all()
    unread = db.query(NotificationDB.id).filter(
        NotificationDB.user_id == user_id, NotificationDB.read_at.is_(None),
    ).count()
    return {"unread": unread, "items": [serialize(row) for row in rows]}


def mark_read(db: Session, user_id: str, ids: Optional[List[str]] = None) -> int:
    query = db.query(NotificationDB).filter(
        NotificationDB.user_id == user_id, NotificationDB.read_at.is_(None),
    )
    if ids is not None:
        query = query.filter(NotificationDB.id.in_(ids))
    now = _naive(_now())
    count = 0
    for row in query.all():
        row.read_at = now
        count += 1
    db.flush()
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


# Known browser Web Push service host suffixes for optional allowlist mode
# (enabled when LLMFED_PUSH_ALLOWED_HOST_SUFFIXES is set).
DEFAULT_PUSH_HOST_SUFFIXES: Tuple[str, ...] = (
    "fcm.googleapis.com",
    "push.services.mozilla.com",
    "push.apple.com",
    "notify.windows.com",
)


def _allowed_push_host_suffixes() -> Tuple[str, ...]:
    raw = (os.getenv("LLMFED_PUSH_ALLOWED_HOST_SUFFIXES") or "").strip()
    if not raw:
        return ()
    if raw.lower() == "default":
        return DEFAULT_PUSH_HOST_SUFFIXES
    suffixes = []
    for part in raw.split(","):
        cleaned = part.strip().lower().lstrip(".").rstrip(".")
        if cleaned:
            suffixes.append(cleaned)
    return tuple(suffixes)


def _host_matches_suffixes(hostname: str, suffixes: Tuple[str, ...]) -> bool:
    return any(hostname == suffix or hostname.endswith(f".{suffix}") for suffix in suffixes)


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return (
        ip.is_global
        and not ip.is_private
        and not ip.is_loopback
        and not ip.is_link_local
        and not ip.is_multicast
        and not ip.is_reserved
        and not ip.is_unspecified
    )


def validate_push_endpoint(endpoint: str) -> str:
    """Validate that a Web Push endpoint is a public HTTPS URL on port 443.

    Raises ``ValueError`` for non-HTTPS, malformed, credential-bearing, non-443,
    unresolvable, or non-public destinations to prevent SSRF.
    """
    cleaned = (endpoint or "").strip()
    if not cleaned or any(ch.isspace() or ord(ch) < 0x20 for ch in cleaned):
        raise ValueError("A push endpoint must be a valid https address")

    parsed = urlparse(cleaned)
    if parsed.scheme != "https":
        raise ValueError("A push endpoint must be an https address")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("A push endpoint must not include embedded credentials")

    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("A push endpoint has an invalid port") from exc
    if port is not None and port != 443:
        raise ValueError("A push endpoint must use port 443")

    hostname = (parsed.hostname or "").rstrip(".").lower()
    if not hostname:
        raise ValueError("A push endpoint must include a host")

    suffixes = _allowed_push_host_suffixes()
    if suffixes and not _host_matches_suffixes(hostname, suffixes):
        raise ValueError("Push endpoint host is not on the allowed push provider list")

    try:
        literal_ip = ipaddress.ip_address(hostname)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        if not _is_public_ip(literal_ip):
            raise ValueError("Push endpoint must resolve to a public IP address")
        return cleaned

    try:
        addrinfos = socket.getaddrinfo(hostname, port or 443, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("Push endpoint host could not be resolved") from exc

    if not addrinfos:
        raise ValueError("Push endpoint host could not be resolved")

    for info in addrinfos:
        sockaddr = info[4]
        addr_str = sockaddr[0] if sockaddr else ""
        try:
            resolved_ip = ipaddress.ip_address(addr_str)
        except ValueError as exc:
            raise ValueError("Push endpoint resolved to an invalid IP address") from exc
        if not _is_public_ip(resolved_ip):
            raise ValueError("Push endpoint must resolve to a public IP address")

    return cleaned


def subscribe(db: Session, user_id: str, endpoint: str, p256dh: str, auth: str) -> PushSubscriptionDB:
    endpoint = validate_push_endpoint(endpoint)
    if not p256dh or not auth:
        raise ValueError("A push subscription needs its p256dh and auth keys")
    row = db.query(PushSubscriptionDB).filter_by(endpoint=endpoint).first()
    if row is None:
        row = PushSubscriptionDB(user_id=user_id, endpoint=endpoint, p256dh=p256dh, auth=auth)
        db.add(row)
    else:  # the same browser signed in as someone else, or new keys
        row.user_id, row.p256dh, row.auth = user_id, p256dh, auth
    db.flush()
    return row


def unsubscribe(db: Session, user_id: str, endpoint: str) -> bool:
    row = db.query(PushSubscriptionDB).filter_by(user_id=user_id, endpoint=(endpoint or "").strip()).first()
    if row is None:
        return False
    db.delete(row)
    db.flush()
    return True


def subscription_count(db: Session, user_id: str) -> int:
    return db.query(PushSubscriptionDB.id).filter_by(user_id=user_id).count()


def _status_code(exc: Exception) -> Optional[int]:
    response = getattr(exc, "response", None)
    return getattr(response, "status_code", None)


def _payload(row: NotificationDB) -> str:
    return json.dumps({"title": row.title, "body": row.body, "url": row.link or "/", "tag": row.kind})


def deliver_pending(db: Session, now: Optional[datetime] = None) -> Dict[str, int]:
    """Send push for alerts not looked at yet. Returns counts by outcome. The caller commits."""
    now = now or _now()
    counts = {"sent": 0, "none": 0, "off": 0, "failed": 0}
    pending = db.query(NotificationDB).filter(NotificationDB.push_state.is_(None)).order_by(
        NotificationDB.created_at, NotificationDB.id,
    ).limit(200).all()
    if not pending:
        return counts
    send = _sender() if push_ready() else None
    oldest = _naive(now - PUSH_MAX_AGE)
    for row in pending:
        if send is None or (row.created_at is not None and _naive(row.created_at) < oldest):
            row.push_state = "off"
            counts["off"] += 1
            continue
        subs = db.query(PushSubscriptionDB).filter_by(user_id=row.user_id).all()
        if not subs:
            row.push_state = "none"
            counts["none"] += 1
            continue
        reached = False
        for sub in subs:
            try:
                validate_push_endpoint(sub.endpoint)
                send(
                    subscription_info={"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                    data=_payload(row),
                    vapid_private_key=_vapid_private_key(),
                    vapid_claims={"sub": _vapid_subject()},
                    ttl=3600,
                )
                reached = True
            except ValueError as exc:
                logger.warning("Blocked push to unsafe endpoint: %s", exc)
            except Exception as exc:
                if _status_code(exc) in (404, 410):  # the browser dropped this subscription
                    db.delete(sub)
                else:
                    logger.warning("Push to a browser failed: %s", exc)
        row.push_state = "sent" if reached else "failed"
        counts["sent" if reached else "failed"] += 1
    cutoff = _naive(now - timedelta(days=KEEP_DAYS))
    db.query(NotificationDB).filter(NotificationDB.created_at < cutoff).delete(synchronize_session=False)
    db.flush()
    return counts


# -- league clock reminders ---------------------------------------------------

def deadline_reminders(db: Session, now: Optional[datetime] = None) -> int:
    """Remind promoters who haven't marked ready that the league clock moves soon.

    One reminder per deadline per promoter, sent when the deadline is two hours
    away (or halfway through the wait, on a clock faster than four hours).
    """
    from game_service import league_clock, turn_service

    now = now or _now()
    sent = 0
    for world in db.query(WorldDB).filter(WorldDB.is_active, WorldDB.is_multiplayer.is_(True)).all():
        current = league_clock.settings(world)
        if not current["on"] or not current["next_at"]:
            continue
        deadline = league_clock._parse(current["next_at"])
        lead = min(DEADLINE_LEAD, timedelta(hours=current["every_hours"]) / 2)
        if deadline is None or not (deadline - lead <= now < deadline):
            continue
        ready = turn_service.ready_players(db, world) if turn_service.tick_mode(world) == turn_service.READY else {}
        minutes = max(1, int((deadline - now).total_seconds() // 60))
        when = f"{minutes // 60} hours" if minutes >= 120 else ("1 hour" if minutes >= 60 else f"{minutes} minutes")
        for player in turn_service.voters(db, world.id):
            if not player.federation_id or player.id in ready:
                continue
            row = notify(
                db, player.user_id, "deadline",
                f"{world.name}: the world moves in {when}",
                f"The league clock moves {current['days']} days at the deadline. Book your show and "
                "mark ready, or autopilot will cover for you.",
                world_id=world.id, link=WORLD, key=f"deadline:{world.id}:{current['next_at']}",
            )
            sent += row is not None
    db.flush()
    return sent


def autopilot_covered(db: Session, world: WorldDB, done: Dict[str, List[str]]) -> None:
    """After the league clock moved the world: tell each promoter autopilot covered what it did."""
    for federation_id, lines in done.items():
        if not lines:
            continue
        notify_players(
            db, world.id, "autopilot", f"{world.name} moved on without you",
            f"Autopilot did {len(lines)} thing{'s' if len(lines) != 1 else ''} for you, such as: {lines[0]}",
            federation_ids=[federation_id], link=PROMOTER,
            key=f"autopilot:{world.id}:{world.current_tick}:{federation_id}",
        )
