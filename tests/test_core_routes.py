"""Tests for core API routes (agents, federations, engine, health, metrics).

Uses FastAPI TestClient to exercise the HTTP layer end-to-end against
an in-memory SQLite database.
"""
import uuid
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from agent_service.database import SessionLocal
from api_gateway.main import app  # noqa: E402
from api_gateway.security import TokenData, get_current_user
from models.game_models import GameFederationDB, PlayerDB, ShowDB, WorldDB

# Table creation for the agent-service tables happens once per session via
# the autouse fixture in tests/conftest.py (init_db() is async and can't be
# called synchronously here at import/collection time).

client = TestClient(
    app,
    base_url="http://localhost",
    raise_server_exceptions=False,
)

# The registered user the module client signs in as (filled by the fixture).
ME = {"id": ""}


@pytest.fixture(scope="module", autouse=True)
def _authenticated_client(_create_agent_service_tables):
    """Register a real user and attach its token to the module client.

    core_routes.py's endpoints require authentication, and get_current_user
    re-validates the token's subject against the users table — a
    self-signed token for a non-existent user id would 401. Depending on
    the session-scoped table-creation fixture ensures the users table
    exists before this registration runs.
    """
    with patch("api_gateway.routes.auth_routes.get_password_hash", lambda p: f"test-hash:{p}"):
        resp = client.post("/game/auth/register", json={
            "email": f"core-routes-{uuid.uuid4().hex[:10]}@test.local",
            "username": f"core_routes_{uuid.uuid4().hex[:10]}",
            "password": "irrelevant",
        })
    token = resp.json()["access_token"]
    ME["id"] = resp.json()["user"]["id"]
    client.headers["Authorization"] = f"Bearer {token}"
    yield


@pytest.fixture
def as_admin(monkeypatch):
    """Sign the module client in as an admin for one test."""
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user,
        lambda: TokenData(user_id=ME["id"], username="core-admin", role="admin"),
    )


@pytest.fixture
def as_someone_else(monkeypatch):
    """Sign the module client in as a different player for one test."""
    monkeypatch.setitem(
        app.dependency_overrides, get_current_user,
        lambda: TokenData(user_id="someone-else", username="someone", role="player"),
    )


def _unique(prefix: str = "") -> str:
    """Generate a unique name for test isolation."""
    return f"{prefix}{uuid.uuid4().hex[:8]}"


class TestWorldShows:
    def test_promotion_scope_before_pagination_and_across_counts(self, listing_url):
        world_id = listing_url.split("/")[2]
        rival_id = _unique("rival-")
        with SessionLocal.begin() as db:
            federation = db.query(GameFederationDB).filter_by(world_id=world_id).one()
            fed_id = federation.id
            other_fed_id = db.query(GameFederationDB).filter_by(name="Other Wrestling").filter(
                GameFederationDB.world_id != world_id,
            ).order_by(GameFederationDB.id).first().id
            db.add(GameFederationDB(id=rival_id, world_id=world_id, name="Rival Wrestling"))
            db.flush()
            db.add_all([
                ShowDB(world_id=world_id, federation_id=rival_id, name=f"Rival {i}",
                       game_date="2026-03-01", is_completed=i < 20)
                for i in range(42)
            ])
            db.query(ShowDB).filter_by(world_id=world_id, name="Show 205").one().is_canceled = True

        for status, offset, expected in (
            ("all", 0, range(205, 180, -1)),
            ("all", 25, range(180, 155, -1)),
            ("completed", 100, range(4, 0, -1)),
            ("upcoming", 75, range(180, 205)),
        ):
            response = client.get(listing_url, params={
                "federation_id": fed_id, "include_counts": True, "status": status,
                "limit": 25, "offset": offset,
            })
            assert response.status_code == 200
            page = response.json()
            assert page["counts"] == {"all": 205, "completed": 104, "upcoming": 100}
            assert [row["name"] for row in page["shows"]] == [f"Show {i}" for i in expected]
            assert all(row["federation_id"] == fed_id for row in page["shows"])

        response = client.get(listing_url, params={"include_counts": True})
        assert response.status_code == 200
        assert response.json()["counts"] == {"all": 247, "completed": 124, "upcoming": 122}
        for invalid_id in (other_fed_id, _unique("missing-"), ""):
            response = client.get(listing_url, params={"federation_id": invalid_id})
            assert response.status_code == 400
            assert response.json()["message"] == "Federation not found in this world"

    @pytest.fixture
    def listing_url(self):
        world_id = _unique("shows-")
        other_id = _unique("other-")
        fed_id = _unique("fed-")
        other_fed = _unique("fed-")
        with SessionLocal.begin() as db:
            db.add_all([WorldDB(id=world_id, name=world_id), WorldDB(id=other_id, name=other_id)])
            db.flush()
            db.add_all([
                GameFederationDB(id=fed_id, world_id=world_id, name="Summit Wrestling"),
                GameFederationDB(id=other_fed, world_id=other_id, name="Other Wrestling"),
            ])
            db.flush()
            db.add(PlayerDB(user_id=ME["id"], world_id=world_id, player_type="promoter", federation_id=fed_id))
            db.add_all([
                ShowDB(id=f"{world_id}-{i:03}", world_id=world_id, federation_id=fed_id,
                       name=f"Show {i}", game_date="2026-02-01" if i > 104 else "2026-01-01",
                       is_completed=i <= 104)
                for i in range(1, 206)
            ])
            db.add(ShowDB(world_id=other_id, federation_id=other_fed, name="Other show",
                          game_date="2026-03-01", is_completed=True))
        return f"/worlds/{world_id}/shows"

    def test_offset_reaches_all_shows_in_stable_order(self, listing_url):
        rows = []
        for offset in (0, 100, 200):
            response = client.get(listing_url, params={"limit": 100, "offset": offset})
            assert response.status_code == 200
            rows.extend(response.json())
        assert [row["name"] for row in rows] == [f"Show {i}" for i in range(205, 0, -1)]
        assert client.get(listing_url, params={"offset": -1}).status_code == 422
        assert client.get(listing_url, params={"limit": 201}).status_code == 422

    @pytest.mark.parametrize(("status", "expected"), [
        ("upcoming", [204, 205, 105]),
        ("completed", [1, 104, 103]),
    ])
    def test_status_orders_by_date_then_id(self, listing_url, status, expected):
        world_id = listing_url.split("/")[2]
        with SessionLocal.begin() as db:
            db.query(ShowDB).filter_by(world_id=world_id, name="Show 1").one().game_date = "2026-01-02"
            for name in ("Show 204", "Show 205"):
                db.query(ShowDB).filter_by(world_id=world_id, name=name).one().game_date = "2026-01-31"

        response = client.get(listing_url, params={"status": status, "limit": 3})
        assert response.status_code == 200
        assert [row["name"] for row in response.json()] == [f"Show {i}" for i in expected]

    def test_filtered_pages_include_global_counts(self, listing_url):
        for status, offset, expected in (
            ("completed", 100, [4, 3, 2, 1]),
            ("upcoming", 100, [205]),
            ("completed", 200, []),
        ):
            response = client.get(listing_url, params={
                "include_counts": True, "status": status, "offset": offset, "limit": 100,
            })
            assert response.status_code == 200
            page = response.json()
            assert page["counts"] == {"all": 205, "completed": 104, "upcoming": 101}
            assert [row["name"] for row in page["shows"]] == [f"Show {i}" for i in expected]
        legacy = client.get(listing_url, params={"limit": 200, "completed_only": True})
        assert legacy.status_code == 200
        assert len(legacy.json()) == 104
        assert all(row["is_completed"] for row in legacy.json())

    def test_canceled_show_is_only_in_all(self, listing_url):
        with SessionLocal.begin() as db:
            show = db.query(ShowDB).filter_by(world_id=listing_url.split("/")[2], name="Show 205").one()
            show.is_canceled = True

        for status in ("all", "upcoming", "completed"):
            response = client.get(listing_url, params={"include_counts": True, "status": status})
            assert response.status_code == 200
            page = response.json()
            assert page["counts"] == {"all": 205, "completed": 104, "upcoming": 100}
            canceled = [row["name"] for row in page["shows"] if row["is_canceled"]]
            assert canceled == (["Show 205"] if status == "all" else [])


# ---------------------------------------------------------------------------
# Health & Monitoring
# ---------------------------------------------------------------------------

class TestHealthRoutes:
    def test_root_returns_welcome(self):
        resp = client.get("/")
        assert resp.status_code == 200
        assert "Welcome" in resp.json()["message"]

    def test_health_check(self):
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert "version" in body
        assert "services" in body

    @pytest.mark.parametrize("path", ["/metrics", "/health/llm", "/metrics/performance"])
    def test_the_servers_own_numbers_are_for_admins(self, path):
        assert client.get(path).status_code == 403

    def test_metrics_endpoint(self, as_admin):
        resp = client.get("/metrics/performance")
        assert resp.status_code == 200
        body = resp.json()
        assert "endpoints" in body
        assert "timestamp" in body

    def test_requests_are_measured_by_route_not_by_address(self, as_admin):
        client.get("/game/worlds/one-world")
        client.get("/no/such/one-world")
        measured = client.get("/metrics/performance").json()["endpoints"]
        assert "GET /game/worlds/{world_id}" in measured
        assert not [name for name in measured if "one-world" in name]

    def test_metrics_reset_is_for_admins(self):
        assert client.post("/metrics/performance/reset").status_code == 403

    def test_metrics_reset(self, as_admin):
        resp = client.post("/metrics/performance/reset")
        assert resp.status_code == 200
        assert resp.json()["message"] == "Metrics reset successfully"

    def test_system_metrics_and_llm_health_require_auth(self):
        anon_client = TestClient(app, base_url="http://localhost", raise_server_exceptions=False)
        assert anon_client.get("/metrics").status_code == 401
        assert anon_client.get("/health/llm").status_code == 401
        # Public liveness probes remain accessible without authentication.
        assert anon_client.get("/health").status_code == 200
        assert anon_client.get("/").status_code == 200

    def test_system_metrics_and_llm_health_require_admin(self):
        assert client.get("/metrics").status_code == 403
        assert client.get("/health/llm").status_code == 403

    def test_system_metrics_and_llm_health_allow_admin(self, as_admin):
        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        metrics_body = metrics_resp.json()
        assert "timestamp" in metrics_body
        assert "websocket" in metrics_body

        health_resp = client.get("/health/llm")
        assert health_resp.status_code == 200
        health_body = health_resp.json()
        assert "status" in health_body

    def test_system_metrics_and_llm_health_sanitize_errors(self, as_admin, monkeypatch):
        from api_gateway.dependencies import get_llm_dependency

        class _ExplodingLLM:
            provider_name = "test-provider"
            model = "test-model"

            def get_budget_summary(self):
                raise RuntimeError("sensitive-internal-budget-error")

            @property
            def provider(self):
                raise RuntimeError("sensitive-internal-provider-error")

        monkeypatch.setitem(app.dependency_overrides, get_llm_dependency, lambda: _ExplodingLLM())

        metrics_resp = client.get("/metrics")
        assert metrics_resp.status_code == 200
        assert metrics_resp.json()["llm_budget"] == {"error": "unavailable"}
        assert "sensitive-internal-budget-error" not in metrics_resp.text

        health_resp = client.get("/health/llm")
        assert health_resp.status_code == 200
        assert health_resp.json()["status"] == "unavailable"
        assert health_resp.json()["detail"] == "LLM provider unavailable"
        assert "sensitive-internal-provider-error" not in health_resp.text


# ---------------------------------------------------------------------------
# Agent CRUD
# ---------------------------------------------------------------------------

def _agent_payload(**overrides):
    base = {
        "user_id": ME["id"],
        "name": _unique("Agent-"),
        "role": "participant",
        "gimmick_description": "A test wrestler",
        "llm_config": {"model_name": "gpt-4", "temperature": 0.7},
        "federation_id": _unique("fed-"),
    }
    base.update(overrides)
    return base


class TestAgentRoutes:
    def test_create_agent(self):
        payload = _agent_payload()
        resp = client.post("/agents", json=payload)
        assert resp.status_code == 201
        body = resp.json()
        assert body["name"] == payload["name"]
        assert body["role"] == "participant"
        assert "agent_id" in body

    def test_create_agent_invalid_role(self):
        payload = _agent_payload(role="invalid_role")
        resp = client.post("/agents", json=payload)
        assert resp.status_code == 422

    def test_get_agent(self):
        create_resp = client.post("/agents", json=_agent_payload())
        agent_id = create_resp.json()["agent_id"]

        resp = client.get(f"/agents/{agent_id}")
        assert resp.status_code == 200
        assert resp.json()["agent_id"] == agent_id

    def test_get_agent_not_found(self):
        resp = client.get("/agents/nonexistent-id")
        assert resp.status_code == 404

    def test_update_agent(self):
        create_resp = client.post("/agents", json=_agent_payload())
        agent_id = create_resp.json()["agent_id"]

        resp = client.patch(f"/agents/{agent_id}", json={"name": "Updated Name"})
        assert resp.status_code == 200
        assert resp.json()["name"] == "Updated Name"

    def test_update_agent_not_found(self):
        resp = client.patch("/agents/nonexistent-id", json={"name": "X"})
        assert resp.status_code == 404

    def test_delete_agent(self):
        create_resp = client.post("/agents", json=_agent_payload())
        agent_id = create_resp.json()["agent_id"]

        resp = client.delete(f"/agents/{agent_id}")
        assert resp.status_code == 204

        resp = client.get(f"/agents/{agent_id}")
        assert resp.status_code == 404

    def test_delete_agent_not_found(self):
        resp = client.delete("/agents/nonexistent-id")
        assert resp.status_code == 404


# ---------------------------------------------------------------------------
# Federation CRUD
# ---------------------------------------------------------------------------

def _fed_payload(**overrides):
    base = {
        "name": _unique("Fed-"),
        "description": "A test federation",
        "tier": "independent",
        "owner_user_id": ME["id"],
    }
    base.update(overrides)
    return base


class TestFederationRoutes:
    def test_create_federation(self):
        payload = _fed_payload()
        resp = client.post("/federations", json=payload)
        assert resp.status_code == 201
        body = resp.json()
        assert body["name"] == payload["name"]
        assert "federation_id" in body

    def test_list_federations(self):
        client.post("/federations", json=_fed_payload())
        resp = client.get("/federations")
        assert resp.status_code == 200
        assert len(resp.json()) >= 1

    def test_get_federation(self):
        create_resp = client.post("/federations", json=_fed_payload())
        fed_id = create_resp.json()["federation_id"]

        resp = client.get(f"/federations/{fed_id}")
        assert resp.status_code == 200
        assert resp.json()["federation_id"] == fed_id

    def test_get_federation_not_found(self):
        resp = client.get("/federations/nonexistent-id")
        assert resp.status_code == 404

    def test_update_federation(self):
        create_resp = client.post("/federations", json=_fed_payload())
        fed_id = create_resp.json()["federation_id"]

        resp = client.patch(f"/federations/{fed_id}", json={"name": _unique("UpdFed-")})
        assert resp.status_code == 200

    def test_delete_federation(self):
        create_resp = client.post("/federations", json=_fed_payload())
        fed_id = create_resp.json()["federation_id"]

        resp = client.delete(f"/federations/{fed_id}")
        assert resp.status_code == 204

    def test_delete_federation_not_found(self):
        resp = client.delete("/federations/nonexistent-id")
        assert resp.status_code == 404

    def test_delete_federation_with_agents_fails(self):
        create_resp = client.post("/federations", json=_fed_payload())
        fed_id = create_resp.json()["federation_id"]

        agent = _agent_payload(federation_id=fed_id)
        client.post("/agents", json=agent)

        resp = client.delete(f"/federations/{fed_id}")
        assert resp.status_code == 409

    def test_list_agents_in_federation(self):
        create_resp = client.post("/federations", json=_fed_payload())
        fed_id = create_resp.json()["federation_id"]

        agent = _agent_payload(federation_id=fed_id)
        client.post("/agents", json=agent)

        resp = client.get(f"/federations/{fed_id}/agents")
        assert resp.status_code == 200
        assert len(resp.json()) >= 1


# ---------------------------------------------------------------------------
# Engine routes
# ---------------------------------------------------------------------------

class TestEngineRoutes:
    def test_engine_advance(self, as_admin):
        from unittest.mock import patch
        from core_engine.engine import Engine
        with patch.object(Engine, 'run_ticks', return_value=[]):
            resp = client.post("/engine/advance?n_ticks=1")
            assert resp.status_code == 200
            assert isinstance(resp.json(), list)

    def test_engine_advance_is_for_admins(self):
        from unittest.mock import patch
        from core_engine.engine import Engine
        with patch.object(Engine, 'run_ticks', return_value=[]) as run:
            assert client.post("/engine/advance?n_ticks=1").status_code == 403
            assert client.post("/prompter/hints", json={"context": {}, "hints": {}}).status_code == 403
        run.assert_not_called()

    def test_engine_advance_is_bounded(self, as_admin):
        from unittest.mock import patch
        from api_gateway.routes.core_routes import MAX_ADVANCE_TICKS
        from core_engine.engine import Engine
        with patch.object(Engine, 'run_ticks', return_value=[]) as run:
            assert client.post(f"/engine/advance?n_ticks={MAX_ADVANCE_TICKS + 1}").status_code == 422
            assert client.post("/engine/advance?n_ticks=0").status_code == 422
            assert client.post(f"/engine/advance?n_ticks={MAX_ADVANCE_TICKS}").status_code == 200
        run.assert_called_once_with(MAX_ADVANCE_TICKS)

    def test_engine_requests(self, as_admin):
        resp = client.get("/engine/requests")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_engine_requests_is_for_admins(self):
        assert client.get("/engine/requests").status_code == 403

    def test_engine_narrative(self, as_admin):
        resp = client.get("/engine/narrative")
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_engine_narrative_is_for_admins(self):
        assert client.get("/engine/narrative").status_code == 403

    def test_engine_debug_is_for_admins(self, monkeypatch):
        assert client.get("/engine/debug").status_code == 403
        monkeypatch.setenv("DEBUG_MODE", "true")
        assert client.get("/engine/debug").status_code == 403

    def test_engine_debug_disabled_by_default(self, as_admin):
        resp = client.get("/engine/debug")
        assert resp.status_code == 404

    def test_engine_debug_returns_tables_and_state_when_enabled(self, as_admin, monkeypatch):
        monkeypatch.setenv("DEBUG_MODE", "true")

        resp = client.get("/engine/debug")

        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert {"agents", "engine_requests"}.issubset(body["tables"])
        assert body["engine_state"]["current_tick"] == app.state.engine.state.current_tick
        assert isinstance(body["engine_state"]["pending_requests"], int)


# ---------------------------------------------------------------------------
# Ownership of legacy agents and federations
# ---------------------------------------------------------------------------

class TestLegacyOwnership:
    def test_cannot_create_for_someone_else(self):
        resp = client.post("/agents", json=_agent_payload(user_id="someone-else"))
        assert resp.status_code == 403
        assert "yourself" in resp.json()["message"]
        assert client.post("/federations", json=_fed_payload(owner_user_id="someone-else")).status_code == 403

    def test_admin_may_create_for_someone_else(self, as_admin):
        assert client.post("/agents", json=_agent_payload(user_id="someone-else")).status_code == 201
        assert client.post("/federations", json=_fed_payload(owner_user_id="someone-else")).status_code == 201

    def test_another_player_cannot_change_my_agent(self, monkeypatch):
        agent_id = client.post("/agents", json=_agent_payload()).json()["agent_id"]
        monkeypatch.setitem(
            app.dependency_overrides, get_current_user,
            lambda: TokenData(user_id="someone-else", username="someone", role="player"),
        )
        assert client.patch(f"/agents/{agent_id}", json={"name": "Stolen"}).status_code == 403
        assert client.delete(f"/agents/{agent_id}").status_code == 403
        assert client.post(f"/agents/{agent_id}/subscribe",
                           params={"webhook_url": "http://example.invalid/hook"}).status_code == 403
        assert client.post(f"/agents/{agent_id}/actions", json={
            "event_id": "evt-1", "chosen_action_id": "punch",
        }).status_code == 403
        app.dependency_overrides.pop(get_current_user)
        resp = client.get(f"/agents/{agent_id}")
        assert resp.status_code == 200
        assert resp.json()["name"] != "Stolen"

    def test_another_player_cannot_change_or_delete_my_federation(self, monkeypatch):
        fed_id = client.post("/federations", json=_fed_payload()).json()["federation_id"]
        monkeypatch.setitem(
            app.dependency_overrides, get_current_user,
            lambda: TokenData(user_id="someone-else", username="someone", role="player"),
        )
        assert client.patch(f"/federations/{fed_id}", json={"name": _unique("Stolen-")}).status_code == 403
        assert client.delete(f"/federations/{fed_id}").status_code == 403
        assert client.post(f"/federations/{fed_id}/subscribe",
                           params={"webhook_url": "http://example.invalid/hook"}).status_code == 403
        app.dependency_overrides.pop(get_current_user)
        assert client.get(f"/federations/{fed_id}").status_code == 200

    def test_admin_may_delete_any_federation(self, monkeypatch):
        fed_id = client.post("/federations", json=_fed_payload()).json()["federation_id"]
        monkeypatch.setitem(
            app.dependency_overrides, get_current_user,
            lambda: TokenData(user_id="an-admin", username="admin", role="admin"),
        )
        assert client.delete(f"/federations/{fed_id}").status_code == 204

    def test_another_player_cannot_read_my_agent(self, monkeypatch):
        agent_id = client.post("/agents", json=_agent_payload()).json()["agent_id"]
        monkeypatch.setitem(
            app.dependency_overrides, get_current_user,
            lambda: TokenData(user_id="someone-else", username="someone", role="player"),
        )
        assert client.get(f"/agents/{agent_id}").status_code == 403
        monkeypatch.setitem(
            app.dependency_overrides, get_current_user,
            lambda: TokenData(user_id="an-admin", username="admin", role="admin"),
        )
        resp = client.get(f"/agents/{agent_id}")
        assert resp.status_code == 200
        assert resp.json()["agent_id"] == agent_id

    def test_another_player_cannot_read_my_federation_or_its_agents(self, monkeypatch):
        fed_id = client.post("/federations", json=_fed_payload()).json()["federation_id"]
        client.post("/agents", json=_agent_payload(federation_id=fed_id))

        monkeypatch.setitem(
            app.dependency_overrides, get_current_user,
            lambda: TokenData(user_id="someone-else", username="someone", role="player"),
        )
        assert client.get(f"/federations/{fed_id}").status_code == 403
        assert client.get(f"/federations/{fed_id}/agents").status_code == 403
        outsider_fed_id = client.post(
            "/federations", json=_fed_payload(owner_user_id="someone-else"),
        ).json()["federation_id"]
        list_resp = client.get("/federations")
        assert list_resp.status_code == 200
        listed_ids = {f["federation_id"] for f in list_resp.json()}
        assert outsider_fed_id in listed_ids
        assert fed_id not in listed_ids

        monkeypatch.setitem(
            app.dependency_overrides, get_current_user,
            lambda: TokenData(user_id="an-admin", username="admin", role="admin"),
        )
        assert client.get(f"/federations/{fed_id}").status_code == 200
        assert client.get(f"/federations/{fed_id}/agents").status_code == 200
        admin_list = client.get("/federations")
        assert admin_list.status_code == 200
        admin_ids = {f["federation_id"] for f in admin_list.json()}
        assert {fed_id, outsider_fed_id}.issubset(admin_ids)

    def test_missing_items_still_404_for_outsiders(self, as_someone_else):
        assert client.get("/agents/nonexistent-id").status_code == 404
        assert client.patch("/agents/nonexistent-id", json={"name": "X"}).status_code == 404
        assert client.get("/federations/nonexistent-id").status_code == 404
        assert client.get("/federations/nonexistent-id/agents").status_code == 404
        assert client.delete("/federations/nonexistent-id").status_code == 404
