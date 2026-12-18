"""
WebSocket hub for real-time game updates.

Players connect to receive live updates about their world:
- Show results
- Storyline developments
- Contract news
- World events

Connection lifecycle:
    connect -> welcome message -> ping/pong heartbeat -> disconnect

A background reaper task periodically closes stale connections that
haven't sent a heartbeat within HEARTBEAT_TIMEOUT_SECONDS.
"""

import asyncio
import logging
import json
import time
from typing import Any, Callable, Dict, Iterable, Optional, Set, Tuple
from fastapi import WebSocket, WebSocketDisconnect

from game_service.tick_feed import events_for

logger = logging.getLogger(__name__)

# Heartbeat interval — clients should send ping within this window
HEARTBEAT_TIMEOUT_SECONDS = 60

# How often the reaper checks for stale connections
_REAPER_INTERVAL_SECONDS = 30

# Event loop captured from startup / WebSocket handlers so sync code can push alerts.
_event_loop: Optional[asyncio.AbstractEventLoop] = None


def _capture_event_loop() -> None:
    global _event_loop
    try:
        _event_loop = asyncio.get_running_loop()
    except RuntimeError:
        pass


class ConnectionManager:
    """Manages WebSocket connections grouped by world_id and user_id.

    All mutations are guarded by an asyncio.Lock to prevent races when
    multiple connections arrive or depart concurrently.
    """

    def __init__(self):
        # world_id -> set of connected websockets
        self.active_connections: Dict[str, Set[WebSocket]] = {}
        # user_id -> set of connected user-channel websockets (/ws/user)
        self.user_connections: Dict[str, Set[WebSocket]] = {}
        # websocket -> last activity timestamp
        self._last_activity: Dict[WebSocket, float] = {}
        # reverse lookup: websocket -> world_id (needed by reaper)
        self._ws_to_world: Dict[WebSocket, str] = {}
        # reverse lookup: websocket -> user_id for /ws/user sockets
        self._ws_to_user_channel: Dict[WebSocket, str] = {}
        # websocket -> (user id, is admin), so each socket gets only its user's private lines
        self._ws_user: Dict[WebSocket, Tuple[Optional[str], bool]] = {}
        # monotonic per-world and per-user event sequence counters
        self._world_seq: Dict[str, int] = {}
        self._user_seq: Dict[str, int] = {}
        self._lock = asyncio.Lock()

    def next_seq(self, world_id: str) -> int:
        """Increment and return the monotonic sequence number for a world."""
        seq = self._world_seq.get(world_id, 0) + 1
        self._world_seq[world_id] = seq
        return seq

    def current_seq(self, world_id: str) -> int:
        """Return the latest sequence number issued for a world."""
        return self._world_seq.get(world_id, 0)

    def next_user_seq(self, user_id: str) -> int:
        """Increment and return the monotonic sequence number for a user channel."""
        seq = self._user_seq.get(user_id, 0) + 1
        self._user_seq[user_id] = seq
        return seq

    async def connect(
        self, websocket: WebSocket, world_id: str, subprotocol: Optional[str] = None,
        user_id: Optional[str] = None, is_admin: bool = False,
    ):
        """Accept and register a new world connection."""
        _capture_event_loop()
        await websocket.accept(subprotocol=subprotocol)
        async with self._lock:
            self._ws_user[websocket] = (user_id, is_admin)
            if world_id not in self.active_connections:
                self.active_connections[world_id] = set()
            self.active_connections[world_id].add(websocket)
            self._last_activity[websocket] = time.monotonic()
            self._ws_to_world[websocket] = world_id
            count = len(self.active_connections[world_id])
        logger.info(
            "WebSocket connected to world %s (%d connections)",
            world_id, count,
        )

    async def disconnect(self, websocket: WebSocket, world_id: str):
        """Remove a world connection and clean up tracking state."""
        async with self._lock:
            if world_id in self.active_connections:
                self.active_connections[world_id].discard(websocket)
                if not self.active_connections[world_id]:
                    del self.active_connections[world_id]
            self._last_activity.pop(websocket, None)
            self._ws_to_world.pop(websocket, None)
            self._ws_user.pop(websocket, None)

    async def connect_user(
        self, websocket: WebSocket, user_id: str, subprotocol: Optional[str] = None,
    ):
        """Accept and register a user-scoped alert stream connection."""
        _capture_event_loop()
        await websocket.accept(subprotocol=subprotocol)
        async with self._lock:
            if user_id not in self.user_connections:
                self.user_connections[user_id] = set()
            self.user_connections[user_id].add(websocket)
            self._last_activity[websocket] = time.monotonic()
            self._ws_to_user_channel[websocket] = user_id
            count = len(self.user_connections[user_id])
        logger.info(
            "User WebSocket connected for user %s (%d connections)",
            user_id, count,
        )

    async def disconnect_user(self, websocket: WebSocket, user_id: str):
        """Remove a user-scoped connection and clean up tracking state."""
        async with self._lock:
            if user_id in self.user_connections:
                self.user_connections[user_id].discard(websocket)
                if not self.user_connections[user_id]:
                    del self.user_connections[user_id]
            self._last_activity.pop(websocket, None)
            self._ws_to_user_channel.pop(websocket, None)

    def touch(self, websocket: WebSocket):
        """Update the last-activity timestamp for heartbeat tracking."""
        self._last_activity[websocket] = time.monotonic()

    async def broadcast_to_world(self, world_id: str, message: dict):
        """Send a message to all connections in a world."""
        await self.send_each(world_id, lambda user_id, is_admin: message)

    async def send_each(self, world_id: str, build: Callable[[Optional[str], bool], Optional[dict]]):
        """Send each connection in a world the message ``build(user_id, is_admin)`` makes for its user."""
        seq = self.next_seq(world_id)
        connections = self.active_connections.get(world_id)
        if not connections:
            return

        # Snapshot the set to avoid RuntimeError if it changes during iteration
        dead: Set[WebSocket] = set()
        for connection in list(connections):
            try:
                payload = build(*self._ws_user.get(connection, (None, False)))
                if payload is None:
                    continue
                if "seq" not in payload:
                    payload = {**payload, "seq": seq}
                await connection.send_json(payload)
            except WebSocketDisconnect:
                dead.add(connection)
            except Exception as e:
                logger.warning(
                    "Failed to send WebSocket message to world %s: %s: %s",
                    world_id, type(e).__name__, e,
                )
                dead.add(connection)

        # Clean up dead connections
        for conn in dead:
            await self.disconnect(conn, world_id)

    async def send_to_user(self, user_id: str, message: dict):
        """Send a message to all /ws/user connections belonging to ``user_id``."""
        seq = self.next_user_seq(user_id)
        connections = self.user_connections.get(user_id)
        if not connections:
            return

        payload = {**message, "seq": seq} if "seq" not in message else message
        dead: Set[WebSocket] = set()
        for connection in list(connections):
            try:
                await connection.send_json(payload)
            except WebSocketDisconnect:
                dead.add(connection)
            except Exception as e:
                logger.warning(
                    "Failed to send user WebSocket message to %s: %s: %s",
                    user_id, type(e).__name__, e,
                )
                dead.add(connection)

        for conn in dead:
            await self.disconnect_user(conn, user_id)

    async def send_personal(self, websocket: WebSocket, message: dict):
        """Send a message to a specific connection."""
        try:
            await websocket.send_json(message)
        except WebSocketDisconnect:
            logger.debug("WebSocket already disconnected during personal send")
        except Exception as e:
            logger.warning(
                "Failed to send personal WebSocket message: %s: %s",
                type(e).__name__, e,
            )

    def get_connection_count(self, world_id: Optional[str] = None) -> int:
        """Get number of active world connections."""
        if world_id:
            return len(self.active_connections.get(world_id, set()))
        return sum(len(conns) for conns in self.active_connections.values())

    def get_user_connection_count(self, user_id: Optional[str] = None) -> int:
        """Get number of active user alert connections."""
        if user_id:
            return len(self.user_connections.get(user_id, set()))
        return sum(len(conns) for conns in self.user_connections.values())

    def get_stale_connections(self) -> list:
        """Return (websocket, world_id) pairs that haven't pinged recently."""
        now = time.monotonic()
        stale = []
        for ws, last in list(self._last_activity.items()):
            if now - last > HEARTBEAT_TIMEOUT_SECONDS:
                world_id = self._ws_to_world.get(ws)
                if world_id:
                    stale.append((ws, world_id))
        return stale

    def get_stale_user_connections(self) -> list:
        """Return (websocket, user_id) pairs on /ws/user that haven't pinged recently."""
        now = time.monotonic()
        stale = []
        for ws, last in list(self._last_activity.items()):
            if now - last > HEARTBEAT_TIMEOUT_SECONDS:
                user_id = self._ws_to_user_channel.get(ws)
                if user_id:
                    stale.append((ws, user_id))
        return stale

    async def close_stale_connections(self) -> int:
        """Close and remove all stale world and user connections. Returns count closed."""
        stale_worlds = self.get_stale_connections()
        for ws, world_id in stale_worlds:
            logger.info("Closing stale WebSocket for world %s", world_id)
            await self.disconnect(ws, world_id)
            try:
                await ws.close(code=1000, reason="heartbeat timeout")
            except Exception:
                pass  # already dead

        stale_users = self.get_stale_user_connections()
        for ws, user_id in stale_users:
            logger.info("Closing stale user WebSocket for user %s", user_id)
            await self.disconnect_user(ws, user_id)
            try:
                await ws.close(code=1000, reason="heartbeat timeout")
            except Exception:
                pass  # already dead

        return len(stale_worlds) + len(stale_users)

    def stats(self) -> dict:
        """Return connection statistics for monitoring."""
        return {
            "total_connections": self.get_connection_count(),
            "worlds": len(self.active_connections),
            "per_world": {
                wid: len(conns) for wid, conns in self.active_connections.items()
            },
            "user_connections": self.get_user_connection_count(),
            "users": len(self.user_connections),
        }


# Singleton manager
manager = ConnectionManager()


# ---------------------------------------------------------------------------
# Background reaper task
# ---------------------------------------------------------------------------

_reaper_task: Optional[asyncio.Task] = None


async def _reaper_loop():
    """Periodically close stale connections."""
    while True:
        await asyncio.sleep(_REAPER_INTERVAL_SECONDS)
        try:
            closed = await manager.close_stale_connections()
            if closed:
                logger.info("Reaper closed %d stale WebSocket connection(s)", closed)
        except Exception as e:
            logger.error("WebSocket reaper error: %s", e)


def start_reaper():
    """Start the stale-connection reaper as a background task.

    Safe to call multiple times — only one reaper runs at a time.
    Call from a FastAPI ``startup`` event handler.
    """
    global _reaper_task
    _capture_event_loop()
    if _reaper_task is None or _reaper_task.done():
        _reaper_task = asyncio.ensure_future(_reaper_loop())
        logger.info("WebSocket stale-connection reaper started")


def stop_reaper():
    """Stop the stale-connection reaper task, if running."""
    global _reaper_task
    if _reaper_task is not None and not _reaper_task.done():
        _reaper_task.cancel()
        logger.info("WebSocket stale-connection reaper stopped")
    _reaper_task = None


# ---------------------------------------------------------------------------
# Public helpers for game services to push updates
# ---------------------------------------------------------------------------

async def publish_tick(world_id: str, result: dict, *, auto: bool):
    """Send the final tick snapshot, then completion notices in day order."""
    day_results = result["day_results"]

    def tick_message(user_id: Optional[str], is_admin: bool) -> dict:
        # A rival's own plans (queued actions, creative plan) go only to them.
        return {
            "type": "tick",
            "world_id": world_id,
            "game_date": result["new_game_date"],
            "tick": result["new_tick"],
            "events": events_for(day_results[-1], user_id, is_admin) if day_results else [],
            "auto": auto,
        }

    await manager.send_each(world_id, tick_message)

    for day in day_results:
        for event in day["events"]:
            description = event.lower()
            if "show" in description and "completed" in description:
                await manager.broadcast_to_world(world_id, {
                    "type": "show_completed",
                    "world_id": world_id,
                    "description": event,
                })


async def publish_advance(job: dict):
    """Send a background advance's progress: how many days are done, and whether it has finished."""
    await manager.broadcast_to_world(job["world_id"], {
        "type": "advance",
        "world_id": job["world_id"],
        "job": job,
    })


def _sanitize_live_view(
    view: Dict[str, Any],
    conn_user_id: Optional[str],
    promoter_user_ids: Set[str],
    reacted_map: Dict[str, str],
) -> Dict[str, Any]:
    """Build a per-connection public live show view with no private promoter fields."""
    sanitized = {k: v for k, v in view.items() if k != "bench"}
    sanitized["you_run_it"] = bool(conn_user_id and conn_user_id in promoter_user_ids)
    segments = []
    for seg in view.get("segments") or []:
        seg_copy = dict(seg)
        if seg_copy.get("status") == "done" and conn_user_id:
            seg_copy["your_reaction"] = reacted_map.get(f"{seg_copy['segment_id']}:{conn_user_id}")
        else:
            seg_copy["your_reaction"] = None
        segments.append(seg_copy)
    sanitized["segments"] = segments
    return sanitized


async def publish_live_show_started(
    world_id: str,
    view: Dict[str, Any],
    promoter_user_ids: Iterable[str],
    reacted_map: Optional[Dict[str, str]] = None,
):
    """Broadcast that a show has gone live with per-connection ownership flags."""
    owners = {uid for uid in promoter_user_ids if uid}
    reacted = dict(reacted_map or {})
    watchers = manager.get_connection_count(world_id)

    def build(user_id: Optional[str], is_admin: bool) -> dict:
        return {
            "type": "live_show_started",
            "world_id": world_id,
            "show_id": view["show_id"],
            "watchers": watchers,
            "show": _sanitize_live_view(view, user_id, owners, reacted),
        }

    await manager.send_each(world_id, build)


async def publish_live_segment_done(
    world_id: str,
    view: Dict[str, Any],
    segment_id: Optional[str],
    promoter_user_ids: Iterable[str],
    reacted_map: Optional[Dict[str, str]] = None,
):
    """Broadcast a completed live segment (or finished show) with sanitized public fields."""
    owners = {uid for uid in promoter_user_ids if uid}
    reacted = dict(reacted_map or {})
    watchers = manager.get_connection_count(world_id)

    def build(user_id: Optional[str], is_admin: bool) -> dict:
        return {
            "type": "live_segment_done",
            "world_id": world_id,
            "show_id": view["show_id"],
            "segment_id": segment_id,
            "watchers": watchers,
            "show": _sanitize_live_view(view, user_id, owners, reacted),
        }

    await manager.send_each(world_id, build)


async def publish_live_audible_called(
    world_id: str,
    view: Dict[str, Any],
    segment_id: Optional[str],
    audible_summary: Optional[str],
    promoter_user_ids: Iterable[str],
    reacted_map: Optional[Dict[str, str]] = None,
):
    """Broadcast an audible call on the next match with sanitized public fields."""
    owners = {uid for uid in promoter_user_ids if uid}
    reacted = dict(reacted_map or {})
    watchers = manager.get_connection_count(world_id)

    def build(user_id: Optional[str], is_admin: bool) -> dict:
        return {
            "type": "live_audible_called",
            "world_id": world_id,
            "show_id": view["show_id"],
            "segment_id": segment_id,
            "audible": audible_summary,
            "watchers": watchers,
            "show": _sanitize_live_view(view, user_id, owners, reacted),
        }

    await manager.send_each(world_id, build)


async def publish_live_reaction_tally(
    world_id: str,
    show_id: str,
    segment_id: str,
    segment_title: str,
    reaction: str,
    counts: Dict[str, int],
    reacted_map: Dict[str, str],
    show_name: Optional[str] = None,
):
    """Broadcast compact reaction count deltas with per-connection ``your_reaction``."""
    watchers = manager.get_connection_count(world_id)
    tally = {k: int(v) for k, v in counts.items()}
    reacted = dict(reacted_map)

    def build(user_id: Optional[str], is_admin: bool) -> dict:
        return {
            "type": "live_reaction_tally",
            "world_id": world_id,
            "show_id": show_id,
            "show_name": show_name,
            "segment_id": segment_id,
            "segment_title": segment_title,
            "reaction": reaction,
            "reactions": tally,
            "your_reaction": reacted.get(f"{segment_id}:{user_id}") if user_id else None,
            "watchers": watchers,
        }

    await manager.send_each(world_id, build)


async def publish_turn_state_delta(
    world_id: str,
    build_turn: Callable[[Optional[str], bool], Dict[str, Any]],
    *,
    summary: Optional[str] = None,
):
    """Broadcast per-connection turn status (ready votes, tick mode, league clock)."""
    def build(user_id: Optional[str], is_admin: bool) -> dict:
        payload: Dict[str, Any] = {
            "type": "turn_state_delta",
            "world_id": world_id,
            "turn": build_turn(user_id, is_admin),
        }
        if summary:
            payload["summary"] = summary
        return payload

    await manager.send_each(world_id, build)


async def publish_league_delta(world_id: str, event_type: str, data: Dict[str, Any]):
    """Broadcast shared-world league rule or host veto updates."""
    await manager.broadcast_to_world(world_id, {
        "type": event_type,
        "world_id": world_id,
        "data": data,
        "timestamp": time.time(),
    })


async def publish_user_alert(user_id: str, item: Dict[str, Any]):
    """Push a single committed alert record to a user's /ws/user connections."""
    await manager.send_to_user(user_id, {
        "type": "notification",
        "item": item,
    })


async def publish_user_event(user_id: str, event_type: str, data: Dict[str, Any]):
    """Push a typed user-scoped event to a user's /ws/user connections."""
    await manager.send_to_user(user_id, {
        "type": event_type,
        **data,
    })


def schedule_user_alert(user_id: str, item: Dict[str, Any]) -> bool:
    """Thread-safe bridge allowing synchronous DB commit hooks to push user alerts."""
    loop = _event_loop
    if loop is None or loop.is_closed():
        return False
    if not manager.user_connections.get(user_id):
        return False
    try:
        asyncio.run_coroutine_threadsafe(publish_user_alert(user_id, item), loop)
        return True
    except RuntimeError:
        return False


async def notify_world(world_id: str, event_type: str, data: dict):
    """Push a typed event to all subscribers of a world.

    Call this from game services (e.g., after a show completes):

        from api_gateway.websocket_hub import notify_world
        await notify_world(world_id, "show_completed", {...})
    """
    await manager.broadcast_to_world(world_id, {
        "type": event_type,
        "data": data,
        "timestamp": time.time(),
    })


# ---------------------------------------------------------------------------
# WebSocket endpoint handlers
# ---------------------------------------------------------------------------

async def user_websocket_endpoint(
    websocket: WebSocket, user_id: str, subprotocol: Optional[str] = None,
):
    """WebSocket endpoint for user-scoped alert updates across all worlds."""
    await manager.connect_user(websocket, user_id, subprotocol)
    try:
        await manager.send_personal(websocket, {
            "type": "connected",
            "channel": "user",
            "user_id": user_id,
            "message": "Connected to user alert stream",
        })

        while True:
            try:
                data = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=HEARTBEAT_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                logger.info("User WebSocket timed out for user %s", user_id)
                await manager.send_personal(websocket, {
                    "type": "error",
                    "message": "Heartbeat timeout — closing connection",
                })
                break

            manager.touch(websocket)
            try:
                msg = json.loads(data)
                msg_type = msg.get("type", "")
                if msg_type == "ping":
                    await manager.send_personal(websocket, {"type": "pong"})
                else:
                    await manager.send_personal(websocket, {
                        "type": "error",
                        "message": f"Unknown message type: {msg_type}",
                    })
            except json.JSONDecodeError:
                await manager.send_personal(websocket, {
                    "type": "error",
                    "message": "Invalid JSON",
                })
    except WebSocketDisconnect:
        logger.info("User WebSocket disconnected for user %s", user_id)
    except Exception as e:
        logger.error("User WebSocket error for user %s: %s: %s", user_id, type(e).__name__, e)
    finally:
        await manager.disconnect_user(websocket, user_id)

async def websocket_endpoint(
    websocket: WebSocket, world_id: str, subprotocol: Optional[str] = None,
    user_id: Optional[str] = None, is_admin: bool = False,
):
    """WebSocket endpoint for world updates."""
    await manager.connect(websocket, world_id, subprotocol, user_id=user_id, is_admin=is_admin)
    try:
        # Send welcome message
        await manager.send_personal(websocket, {
            "type": "connected",
            "world_id": world_id,
            "message": "Connected to world feed",
        })

        # Keep connection alive, handle incoming messages.
        # asyncio.wait_for enforces a receive timeout so silent clients
        # don't hold connections open forever.
        while True:
            try:
                data = await asyncio.wait_for(
                    websocket.receive_text(),
                    timeout=HEARTBEAT_TIMEOUT_SECONDS,
                )
            except asyncio.TimeoutError:
                # Client hasn't sent anything within the heartbeat window
                logger.info("WebSocket timed out for world %s", world_id)
                await manager.send_personal(websocket, {
                    "type": "error",
                    "message": "Heartbeat timeout — closing connection",
                })
                break

            manager.touch(websocket)
            try:
                msg = json.loads(data)
                msg_type = msg.get("type", "")

                if msg_type == "ping":
                    await manager.send_personal(websocket, {"type": "pong"})
                elif msg_type == "subscribe":
                    await manager.send_personal(websocket, {
                        "type": "subscribed",
                        "channel": msg.get("channel", "all"),
                    })
                else:
                    await manager.send_personal(websocket, {
                        "type": "error",
                        "message": f"Unknown message type: {msg_type}",
                    })
            except json.JSONDecodeError:
                await manager.send_personal(websocket, {
                    "type": "error",
                    "message": "Invalid JSON",
                })
    except WebSocketDisconnect:
        logger.info("WebSocket disconnected from world %s", world_id)
    except Exception as e:
        logger.error("WebSocket error for world %s: %s: %s", world_id, type(e).__name__, e)
    finally:
        await manager.disconnect(websocket, world_id)
