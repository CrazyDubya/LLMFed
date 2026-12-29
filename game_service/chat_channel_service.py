"""Results in your group chat: a world posts what happened to a channel its host connects.

Off until a world's host pastes a Discord or Slack webhook address, and it goes nowhere else: the
address has to be one of theirs, over https, and redirects aren't followed. The host picks what is
posted: results, title changes, and a warning before the league clock moves the world. Only
things every player in the world can already see are sent, and nothing in a message can ping anyone.

A webhook address is a password for the channel. It is kept in a table that checkpoints and
exports leave out, and nobody is shown it again, the host included.

Messages go out from the same background step as browser alerts. After five failures in a row, or when
the chat service says the address is gone, it stops and says why.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from game_service import invite_service
from models.game_models import (
    ChampionshipDB, ChampionshipHistoryDB, ChatChannelDB, GameFederationDB, GameWrestlerDB, ShowDB, WorldDB,
)

logger = logging.getLogger(__name__)

SERVICES = {
    "discord": re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\d{5,25}/[\w-]{20,120}\Z"),
    "slack": re.compile(r"https://hooks\.slack\.com/services/[A-Z0-9]{5,20}/[A-Z0-9]{5,20}/[A-Za-z0-9]{10,60}\Z"),
}
NAMES = {"discord": "Discord", "slack": "Slack"}
KINDS = ("results", "titles", "deadlines")
LINES, LONGEST = 15, 1800
FAILURES, TIMEOUT = 5, 5.0
WINDOW_DAYS, REMEMBER = 3, 80      # a show can finish a day after its date, so look back a little


def service_of(url: str) -> str:
    for name, shape in SERVICES.items():
        if shape.match(url):
            return name
    raise ValueError("Paste a Discord or Slack webhook address. Nothing else can be connected.")


def _require_host(world: WorldDB, user_id: str) -> None:
    if not invite_service.is_host(world, user_id):
        raise PermissionError("Only the host can connect a chat channel.")


def connect(db: Session, world: WorldDB, user_id: str, url: Optional[str], kinds: List[str]) -> None:
    """Connect a channel, or change what goes to the one that's there by leaving ``url`` out."""
    _require_host(world, user_id)
    if not kinds or any(k not in KINDS for k in kinds):
        raise ValueError("Pick what to post: results, title changes or deadlines.")
    row = db.get(ChatChannelDB, world.id)
    if url:
        service_of(url.strip())
    elif row is None:
        raise ValueError("Paste a Discord or Slack webhook address first.")
    if row is None:
        row = ChatChannelDB(world_id=world.id, url="", kinds=[], posted=_happened(db, world)["ids"])
        db.add(row)
    if url:
        row.url, row.failures, row.stopped = url.strip(), 0, None
    row.kinds, row.connected_by = sorted(set(kinds)), user_id
    db.flush()


def disconnect(db: Session, world: WorldDB, user_id: str) -> None:
    _require_host(world, user_id)
    row = db.get(ChatChannelDB, world.id)
    if row is not None:
        db.delete(row)
        db.flush()


def view(db: Session, world: WorldDB, user_id: str) -> Dict[str, Any]:
    row = db.get(ChatChannelDB, world.id)
    return {"host": invite_service.is_host(world, user_id), "connected": row is not None,
            "service": NAMES[service_of(str(row.url))] if row else None, "kinds": list(row.kinds) if row else [], "stopped": row.stopped if row else None}


# -- what to say ------------------------------------------------------------------------------

def _happened(db: Session, world: WorldDB) -> Dict[str, Any]:
    """The last few days' finished shows and new champions, oldest first, each with an id to post it once."""
    today = str(world.current_game_date)
    start = (datetime.fromisoformat(today) - timedelta(days=WINDOW_DAYS)).date().isoformat()
    feds = {f.id: f.name for f in db.query(GameFederationDB).filter(GameFederationDB.world_id == world.id)}
    shows = [(f"show:{s.id}", "results", s.game_date, f"{s.name} ({feds.get(s.federation_id, '?')}): {s.overall_rating or 0:.1f} stars, {s.attendance or 0:,} fans")
             for s in db.query(ShowDB).filter(ShowDB.world_id == world.id, ShowDB.is_completed.is_(True), ShowDB.game_date >= start)]
    belts = [(f"belt:{r.id}", "titles", r.reign_start, f"New champion: {w} won the {c}") for r, w, c in db.query(
        ChampionshipHistoryDB, GameWrestlerDB.name, ChampionshipDB.name).join(
        ChampionshipDB, ChampionshipDB.id == ChampionshipHistoryDB.championship_id).join(
        GameWrestlerDB, GameWrestlerDB.id == ChampionshipHistoryDB.wrestler_id).filter(
        ChampionshipDB.world_id == world.id, ChampionshipHistoryDB.reign_start >= start)]
    rows = sorted(shows + belts, key=lambda r: (str(r[2]), r[1], r[0]))
    return {"rows": rows, "ids": [r[0] for r in rows]}


def _deadline(world: WorldDB, now: datetime) -> Optional[tuple]:
    """(key, line) when the league clock is about to move the world."""
    from game_service import league_clock
    from game_service.notification_service import DEADLINE_LEAD

    clock = league_clock.settings(world)
    at = league_clock._parse(clock["next_at"]) if clock["on"] and clock["next_at"] else None
    if at is None or not at - min(DEADLINE_LEAD, timedelta(hours=clock["every_hours"]) / 2) <= now < at:
        return None
    minutes = max(1, int((at - now).total_seconds() // 60))
    when = f"{minutes // 60} hours" if minutes >= 120 else "1 hour" if minutes >= 60 else f"{minutes} minutes"
    return str(clock["next_at"]), f"The world moves {clock['days']} days in {when}. Book your show and mark ready."


def _payload(service: str, text: str) -> Dict[str, Any]:
    if service == "discord":
        return {"content": text, "allowed_mentions": {"parse": []}}
    return {"text": text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")}


def _text(world: WorldDB, lines: List[str]) -> str:
    more = len(lines) - LINES
    body = "\n".join(lines[-LINES:])[:LONGEST]
    return f"{world.name}, {world.current_game_date}\n{body}" + (f"\nand {more} more" if more > 0 else "")


def _post(url: str, payload: Dict[str, Any]) -> int:
    import httpx
    return httpx.post(url, json=payload, timeout=TIMEOUT, follow_redirects=False).status_code


def _send(row: ChatChannelDB, text: str, post: Optional[Callable] = None) -> bool:
    """One message. Counts failures and stops after too many. The address never goes in a log."""
    url = str(row.url)
    try:
        status = (post or _post)(url, _payload(service_of(url), text))
    except Exception as e:
        status = 0
        logger.warning("A chat channel for world %s couldn't be reached: %s", row.world_id, type(e).__name__)
    if 200 <= status < 300:
        row.failures = 0
        return True
    row.failures = (row.failures or 0) + 1
    if status in (401, 403, 404, 410):
        row.stopped = f"{NAMES[service_of(url)]} says that address doesn't work any more. Connect it again."
    elif row.failures >= FAILURES:
        row.stopped = f"{NAMES[service_of(url)]} couldn't be reached {FAILURES} times in a row. Connect it again to restart."
    return False


def try_it(db: Session, world: WorldDB, user_id: str, post: Optional[Callable] = None) -> bool:
    """The host's own test message."""
    _require_host(world, user_id)
    row = db.get(ChatChannelDB, world.id)
    if row is None:
        raise ValueError("Connect a channel first.")
    sent = _send(row, f"{world.name} will post here.", post)
    if sent:
        row.stopped = None
    db.flush()
    return sent


def deliver_pending(db: Session, now: Optional[datetime] = None, post: Optional[Callable] = None) -> int:
    """Post what's new for every connected world. Returns how many messages went out. The caller commits."""
    now, sent = now or datetime.now(timezone.utc), 0
    for row, world in db.query(ChatChannelDB, WorldDB).join(WorldDB, WorldDB.id == ChatChannelDB.world_id).filter(
            ChatChannelDB.stopped.is_(None)).all():
        found = _happened(db, world)
        known = set(row.posted or [])
        fresh = [r for r in found["rows"] if r[0] not in known]
        lines = [r[3] for r in fresh if r[1] in row.kinds]
        due = _deadline(world, now) if "deadlines" in row.kinds else None
        if due and due[0] != row.last_deadline:
            lines.append(due[1])
        if lines and not _send(row, _text(world, lines), post):
            continue  # try the same news again next time
        sent += bool(lines)
        if fresh:
            row.posted = ([*(row.posted or []), *(r[0] for r in fresh)])[-max(REMEMBER, len(found["ids"])):]
        if due:
            row.last_deadline = due[0]
    db.flush()
    return sent
