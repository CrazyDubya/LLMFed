"""Tests for /ws/user alert stream, per-world sequence numbers, and sanitized delta broadcasts."""

import time
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from api_gateway import websocket_hub
from api_gateway.main import app
from game_service import notification_service
from models.core_models import UserDB, WorldDB
from models.db_models import Base

WS_POLICY_VIOLATION = 1008


def _register(client: TestClient) -> dict:
    suffix = uuid4().hex[:10]
    with patch("api_gateway.routes.auth_routes.get_password_hash", lambda p: f"test-hash:{p}"):
        response = client.post("/game/auth/register", json={
            "email": f"rt-{suffix}@example.com",
            "username": f"rt_{suffix}",
            "password": "correct-password",
        })
    assert response.status_code == 201
    return response.json()


@pytest.fixture
def client():
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client


def test_user_alert_stream_connects_and_handles_heartbeat(client):
    reg = _register(client)
    token = reg["access_token"]
    user_id = reg["user"]["id"]
    with client.websocket_connect("ws://localhost/ws/user", subprotocols=["bearer", token]) as ws:
        assert ws.accepted_subprotocol == "bearer"
        welcome = ws.receive_json()
        assert welcome["type"] == "connected"
        assert welcome["channel"] == "user"
        assert welcome["user_id"] == user_id
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_user_alert_stream_rejects_unauthenticated(client):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("ws://localhost/ws/user"):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION


@pytest.mark.asyncio
async def test_stale_user_and_world_connections_are_reaped():
    mgr = websocket_hub.ConnectionManager()
    ws_world = AsyncMock()
    ws_user = AsyncMock()
    await mgr.connect(ws_world, "w-stale", user_id="u1")
    await mgr.connect_user(ws_user, "u1")

    # Age both connections past HEARTBEAT_TIMEOUT_SECONDS
    old = time.monotonic() - (websocket_hub.HEARTBEAT_TIMEOUT_SECONDS + 5)
    mgr._last_activity[ws_world] = old
    mgr._last_activity[ws_user] = old

    closed = await mgr.close_stale_connections()
    assert closed == 2
    assert mgr.get_connection_count("w-stale") == 0
    assert mgr.get_user_connection_count("u1") == 0
    ws_world.close.assert_awaited_once()
    ws_user.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_per_world_sequence_numbers_and_sanitized_live_deltas(monkeypatch):
    mgr = websocket_hub.ConnectionManager()
    monkeypatch.setattr(websocket_hub, "manager", mgr)

    promoter_ws = AsyncMock()
    spectator_ws = AsyncMock()
    await mgr.connect(promoter_ws, "w-live", user_id="u-promoter")
    await mgr.connect(spectator_ws, "w-live", user_id="u-spectator")

    view_with_bench = {
        "show_id": "show-1",
        "name": "Friday Night Chaos",
        "game_date": "2026-04-12",
        "status": "live",
        "crowd": 72,
        "segments": [
            {
                "segment_id": "seg-1",
                "position": 1,
                "type": "match",
                "title": "Opening Tag",
                "status": "done",
                "rating": 4.2,
                "crowd": "pop",
                "audible": None,
                "reactions": {"fire": 1},
                "your_reaction": None,
            },
        ],
        "audibles_left": 3,
        "next_is_match": True,
        "overall_rating": None,
        "attendance": None,
        "run_in_fee": 1500,
        "change_finish_morale": 8,
        "reactions": ["cheer", "boo", "fire", "sleep"],
        "bench": [{"wrestler_id": "secret-1", "name": "Secret Run-In"}],
    }
    reacted = {"seg-1:u-spectator": "fire"}

    await websocket_hub.publish_live_segment_done(
        "w-live", view_with_bench, "seg-1", ["u-promoter"], reacted,
    )
    await websocket_hub.publish_live_reaction_tally(
        "w-live", "show-1", "seg-1", "Opening Tag", "fire", {"fire": 2},
        {"seg-1:u-spectator": "fire", "seg-1:u-promoter": "cheer"},
        show_name="Friday Night Chaos",
    )

    p_seg = promoter_ws.send_json.await_args_list[0].args[0]
    s_seg = spectator_ws.send_json.await_args_list[0].args[0]
    assert p_seg["type"] == "live_segment_done"
    assert p_seg["seq"] == 1 and s_seg["seq"] == 1
    assert p_seg["show"]["you_run_it"] is True
    assert s_seg["show"]["you_run_it"] is False
    assert "bench" not in p_seg["show"]
    assert "bench" not in s_seg["show"]
    assert p_seg["show"]["segments"][0]["your_reaction"] is None
    assert s_seg["show"]["segments"][0]["your_reaction"] == "fire"

    p_react = promoter_ws.send_json.await_args_list[1].args[0]
    s_react = spectator_ws.send_json.await_args_list[1].args[0]
    assert p_react["type"] == "live_reaction_tally"
    assert p_react["seq"] == 2 and s_react["seq"] == 2
    assert p_react["your_reaction"] == "cheer"
    assert s_react["your_reaction"] == "fire"
    assert p_react["reactions"] == {"fire": 2}


@pytest.mark.asyncio
async def test_turn_state_delta_personalizes_per_connection(monkeypatch):
    mgr = websocket_hub.ConnectionManager()
    monkeypatch.setattr(websocket_hub, "manager", mgr)

    host_ws = AsyncMock()
    guest_ws = AsyncMock()
    await mgr.connect(host_ws, "w-turn", user_id="u-host")
    await mgr.connect(guest_ws, "w-turn", user_id="u-guest")

    def build_turn(user_id, is_admin):
        return {
            "world_id": "w-turn",
            "shared": True,
            "tick_mode": "ready",
            "is_host": user_id == "u-host",
            "can_advance": user_id == "u-host" or is_admin,
            "you_are_ready": user_id == "u-guest",
            "players": [
                {"name": "Host Fed", "player_type": "promoter", "is_host": True, "ready": False,
                 "days": None, "is_you": user_id == "u-host"},
                {"name": "Guest Fed", "player_type": "promoter", "is_host": False, "ready": True,
                 "days": 7, "is_you": user_id == "u-guest"},
            ],
        }

    await websocket_hub.publish_turn_state_delta("w-turn", build_turn, summary="Guest Fed marked ready (1/2)")

    host_msg = host_ws.send_json.await_args_list[0].args[0]
    guest_msg = guest_ws.send_json.await_args_list[0].args[0]
    assert host_msg["seq"] == 1 and guest_msg["seq"] == 1
    assert host_msg["turn"]["is_host"] is True
    assert host_msg["turn"]["you_are_ready"] is False
    assert host_msg["turn"]["players"][0]["is_you"] is True
    assert guest_msg["turn"]["is_host"] is False
    assert guest_msg["turn"]["you_are_ready"] is True
    assert guest_msg["turn"]["players"][1]["is_you"] is True


def test_notification_service_pushes_only_on_commit(monkeypatch):
    pushed = []
    monkeypatch.setattr(websocket_hub, "schedule_user_alert", lambda uid, item: pushed.append((uid, item)) or True)

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    try:
        session.add(WorldDB(id="w1", name="Test World", current_game_date="2026-04-12"))
        session.add(UserDB(id="u1", username="u1", email="u1@example.test", password_hash="x"))
        session.commit()

        # Rolled-back notification must NOT be pushed
        notification_service.notify(session, "u1", "deal", "Should roll back", world_id="w1")
        session.rollback()
        assert pushed == []

        # Committed notification MUST be pushed
        notification_service.notify(session, "u1", "request", "Kaine wants a title shot", world_id="w1")
        assert pushed == []  # not pushed before commit
        session.commit()
        assert len(pushed) == 1
        assert pushed[0][0] == "u1"
        assert pushed[0][1]["title"] == "Kaine wants a title shot"
        assert pushed[0][1]["world_id"] == "w1"
    finally:
        session.close()
        engine.dispose()
