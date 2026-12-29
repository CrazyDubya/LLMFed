"""Regression coverage for the world feed's FastAPI WebSocket route."""

import asyncio
from unittest.mock import patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agent_service.database import AsyncSessionLocal, SessionLocal
from api_gateway.main import app
from api_gateway.security import hash_api_key
from models.game_models import UserDB

WS_POLICY_VIOLATION = 1008


def _register(client: TestClient) -> dict:
    suffix = uuid4().hex[:10]
    with patch("api_gateway.routes.auth_routes.get_password_hash", lambda p: f"test-hash:{p}"):
        response = client.post("/game/auth/register", json={
            "email": f"ws-{suffix}@example.com",
            "username": f"ws_{suffix}",
            "password": "correct-password",
        })
    assert response.status_code == 201
    return response.json()


def _create_world(client: TestClient, access_token: str) -> str:
    response = client.post(
        "/game/new-game",
        headers={"Authorization": f"Bearer {access_token}"},
        json={
            "world": {"name": f"WS World {uuid4().hex[:6]}", "world_config": {"seed": 7}},
            "player": {"player_type": "promoter", "federation_name": "WS Wrestling"},
        },
    )
    assert response.status_code == 201, response.text
    return response.json()["world_id"]


@pytest.fixture
def client():
    with TestClient(app, base_url="http://localhost") as test_client:
        yield test_client


def test_world_feed_connects_and_handles_messages(client):
    token = _register(client)["access_token"]
    world_id = _create_world(client, token)
    with client.websocket_connect(f"ws://localhost/ws/{world_id}", subprotocols=["bearer", token]) as websocket:
        assert websocket.accepted_subprotocol == "bearer"
        assert websocket.receive_json() == {
            "type": "connected",
            "world_id": world_id,
            "message": "Connected to world feed",
        }
        websocket.send_json({"type": "ping"})
        assert websocket.receive_json() == {"type": "pong"}
        websocket.send_text("")
        assert websocket.receive_json() == {
            "type": "error", "message": "Invalid JSON",
        }
        websocket.send_json({"type": "unknown"})
        assert websocket.receive_json() == {
            "type": "error", "message": "Unknown message type: unknown",
        }


@pytest.mark.parametrize(("subprotocols", "headers"), [
    ([], {}),
    (["bearer", "not-a-jwt"], {}),
    ([], {"Authorization": "Bearer not-a-jwt"}),
    ([], {"X-API-Key": "not-a-key"}),
], ids=["no-credentials", "bad-subprotocol-token", "bad-bearer", "bad-api-key"])
def test_world_feed_rejects_unauthenticated_clients(client, subprotocols, headers):
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("ws://localhost/ws/test-world", subprotocols=subprotocols, headers=headers):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION


def test_world_feed_accepts_bearer_header_and_api_key(client):
    registered = _register(client)
    world_id = _create_world(client, registered["access_token"])
    bearer = {"Authorization": f"Bearer {registered['access_token']}"}
    api_key = client.post("/game/auth/api-key", headers=bearer).json()["api_key"]
    user_id = registered["user"]["id"]

    async def load_stored_api_key():
        async with AsyncSessionLocal() as db:
            user = await db.get(UserDB, user_id)
            return user.api_key

    stored_digest = asyncio.run(load_stored_api_key())
    assert stored_digest != api_key
    assert stored_digest == hash_api_key(api_key)

    for headers in (bearer, {"X-API-Key": api_key}):
        with client.websocket_connect(f"ws://localhost/ws/{world_id}", headers=headers) as websocket:
            assert websocket.receive_json()["type"] == "connected"

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect("ws://localhost/ws/test-world", headers={"X-API-Key": stored_digest}):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION


def test_world_feed_ignores_token_in_query_string(client):
    token = _register(client)["access_token"]
    world_id = _create_world(client, token)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(f"ws://localhost/ws/{world_id}?token={token}"):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION


def test_world_feed_rejects_unrelated_signed_in_user(client):
    owner = _register(client)
    outsider = _register(client)
    world_id = _create_world(client, owner["access_token"])

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"ws://localhost/ws/{world_id}",
            subprotocols=["bearer", outsider["access_token"]],
        ):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION
    assert exc_info.value.reason == "World not found"


def test_world_feed_rejects_nonexistent_world(client):
    user = _register(client)
    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"ws://localhost/ws/nonexistent-{uuid4().hex[:8]}",
            subprotocols=["bearer", user["access_token"]],
        ):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION
    assert exc_info.value.reason == "World not found"


def test_world_feed_allows_invited_spectator_and_blocks_after_removal(client):
    owner = _register(client)
    spectator = _register(client)
    world_id = _create_world(client, owner["access_token"])
    owner_headers = {"Authorization": f"Bearer {owner['access_token']}"}
    spectator_headers = {"Authorization": f"Bearer {spectator['access_token']}"}

    invite = client.post(
        f"/game/worlds/{world_id}/invites",
        headers=owner_headers,
        json={"role": "watch"},
    )
    assert invite.status_code == 201, invite.text
    join = client.post(
        f"/game/worlds/{world_id}/spectators",
        headers=spectator_headers,
        json={"invite_code": invite.json()["code"]},
    )
    assert join.status_code == 201, join.text

    with client.websocket_connect(
        f"ws://localhost/ws/{world_id}",
        subprotocols=["bearer", spectator["access_token"]],
    ) as websocket:
        assert websocket.receive_json()["type"] == "connected"

    removed = client.delete(
        f"/game/worlds/{world_id}/spectators/{spectator['user']['id']}",
        headers=spectator_headers,
    )
    assert removed.status_code == 204, removed.text

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"ws://localhost/ws/{world_id}",
            subprotocols=["bearer", spectator["access_token"]],
        ):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION
    assert exc_info.value.reason == "World not found"


def test_world_feed_allows_admin_for_existing_world_only(client):
    owner = _register(client)
    admin = _register(client)
    world_id = _create_world(client, owner["access_token"])

    with SessionLocal() as db:
        db_user = db.get(UserDB, admin["user"]["id"])
        assert db_user is not None
        db_user.role = "admin"
        db.commit()

    with client.websocket_connect(
        f"ws://localhost/ws/{world_id}",
        subprotocols=["bearer", admin["access_token"]],
    ) as websocket:
        assert websocket.receive_json()["type"] == "connected"

    with pytest.raises(WebSocketDisconnect) as exc_info:
        with client.websocket_connect(
            f"ws://localhost/ws/nonexistent-{uuid4().hex[:8]}",
            subprotocols=["bearer", admin["access_token"]],
        ):
            pass
    assert exc_info.value.code == WS_POLICY_VIOLATION
    assert exc_info.value.reason == "World not found"
