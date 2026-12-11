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
from typing import Callable, Dict, Optional, Set, Tuple
from fastapi import WebSocket, WebSocketDisconnect

from game_service.tick_feed import events_for

logger = logging.getLogger(__name__)

# Heartbeat interval — clients should send ping within this window
HEARTBEAT_TIMEOUT_SECONDS = 60

# How often the reaper checks for stale connections
_REAPER_INTERVAL_SECONDS = 30


class ConnectionManager:
    """Manages WebSocket connections grouped by world_id.

    All mutations are guarded by an asyncio.Lock to prevent races when
    multiple connections arrive or depart concurrently.
    """

    def __init__(self):
        # world_id -> set of connected websockets
        self.active_connections: Dict[str, Set[WebSocket]] = {}
        # websocket -> (world_id, last activity timestamp)
        self._last_activity: Dict[WebSocket, float] = {}
        # reverse lookup: websocket -> world_id (needed by reaper)
        self._ws_to_world: Dict[WebSocket, str] = {}
        # websocket -> (user id, is admin), so each socket gets only its user's private lines
        self._ws_user: Dict[WebSocket, Tuple[Optional[str], bool]] = {}
        self._lock = asyncio.Lock()

    async def connect(
        self, websocket: WebSocket, world_id: str, subprotocol: Optional[str] = None,
        user_id: Optional[str] = None, is_admin: bool = False,
    ):
        """Accept and register a new connection."""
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
        """Remove a connection and clean up tracking state."""
        async with self._lock:
            if world_id in self.active_connections:
                self.active_connections[world_id].discard(websocket)
                if not self.active_connections[world_id]:
                    del self.active_connections[world_id]
            self._last_activity.pop(websocket, None)
            self._ws_to_world.pop(websocket, None)
            self._ws_user.pop(websocket, None)

    def touch(self, websocket: WebSocket):
        """Update the last-activity timestamp for heartbeat tracking."""
        self._last_activity[websocket] = time.monotonic()

    async def broadcast_to_world(self, world_id: str, message: dict):
        """Send a message to all connections in a world."""
        await self.send_each(world_id, lambda user_id, is_admin: message)

    async def send_each(self, world_id: str, build: Callable[[Optional[str], bool], dict]):
        """Send each connection in a world the message ``build(user_id, is_admin)`` makes for its user."""
        connections = self.active_connections.get(world_id)
        if not connections:
            return

        # Snapshot the set to avoid RuntimeError if it changes during iteration
        dead: Set[WebSocket] = set()
        for connection in list(connections):
            try:
                await connection.send_json(build(*self._ws_user.get(connection, (None, False))))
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
        """Get number of active connections."""
        if world_id:
            return len(self.active_connections.get(world_id, set()))
        return sum(len(conns) for conns in self.active_connections.values())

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

    async def close_stale_connections(self) -> int:
        """Close and remove all stale connections. Returns count closed."""
        stale = self.get_stale_connections()
        for ws, world_id in stale:
            logger.info("Closing stale WebSocket for world %s", world_id)
            await self.disconnect(ws, world_id)
            try:
                await ws.close(code=1000, reason="heartbeat timeout")
            except Exception:
                pass  # already dead
        return len(stale)

    def stats(self) -> dict:
        """Return connection statistics for monitoring."""
        return {
            "total_connections": self.get_connection_count(),
            "worlds": len(self.active_connections),
            "per_world": {
                wid: len(conns) for wid, conns in self.active_connections.items()
            },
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
# WebSocket endpoint handler
# ---------------------------------------------------------------------------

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
