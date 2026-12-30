"""Regression tests verifying async routes do not block the event loop
and LLMAbstraction.provider does not hold _provider_lock across network I/O.
"""

import asyncio
import gc
import http.server
import json
import socketserver
import threading
import time
import uuid

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import create_engine, event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from agent_service.database import get_db, get_db_sync
from api_gateway import websocket_hub
from api_gateway.dependencies import get_llm_dependency
from api_gateway.main import app
from api_gateway.routes import advance_routes
from api_gateway.security import TokenData, get_current_user
from game_service import advance_jobs
from llm_abstraction.provider import LLMAbstraction, LLMProviderBase, _PROVIDER_REGISTRY
from models.core_models import WorldDB
from models.db_models import Base
from models.game_models import GameFederationDB, PlayerDB, ShowDB, UserDB


class _DelayedStubHandler(http.server.BaseHTTPRequestHandler):
    delay = 0.25

    def do_GET(self):
        time.sleep(self.delay)
        if self.path.endswith("/api/tags"):
            body = json.dumps({"models": [{"name": "stub-model"}]}).encode()
        elif self.path.endswith("/models"):
            body = json.dumps({"data": [{"id": "stub-model"}]}).encode()
        else:
            body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        pass


class _ThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True


@pytest.fixture
def delayed_http_stub():
    server = _ThreadingHTTPServer(("127.0.0.1", 0), _DelayedStubHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()


@pytest_asyncio.fixture
async def isolated_env(tmp_path, monkeypatch):
    """Isolated SQLite DB (sync + async) and ASGI AsyncClient with warmed-up app."""
    db_path = tmp_path / "nonblocking.db"
    sync_engine = create_engine(
        f"sqlite:///{db_path}",
        connect_args={"check_same_thread": False, "timeout": 30},
        poolclass=NullPool,
    )
    Base.metadata.create_all(sync_engine)
    sync_sessions = sessionmaker(bind=sync_engine, autoflush=False)

    async_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path}",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )
    async_sessions = async_sessionmaker(
        bind=async_engine, class_=AsyncSession, expire_on_commit=False
    )

    async def _override_get_db():
        async with async_sessions() as session:
            yield session

    def _override_get_db_sync():
        with sync_sessions() as session:
            yield session

    user_id = str(uuid.uuid4())
    world_id = str(uuid.uuid4())
    fed_id = str(uuid.uuid4())
    with sync_sessions.begin() as db:
        db.add(UserDB(
            id=user_id,
            username="nb_user",
            email="nb_user@example.test",
            password_hash="unused",
        ))
        db.add(WorldDB(id=world_id, name="NB World", current_game_date="2026-01-01"))
        db.add(GameFederationDB(id=fed_id, world_id=world_id, name="NB Fed"))
        db.add(PlayerDB(
            id=str(uuid.uuid4()),
            user_id=user_id,
            world_id=world_id,
            federation_id=fed_id,
            player_type="promoter",
        ))
        db.add_all([
            ShowDB(
                world_id=world_id,
                federation_id=fed_id,
                name=f"NB Show {i}",
                game_date="2026-01-01",
                is_completed=(i % 2 == 0),
            )
            for i in range(15)
        ])

    monkeypatch.setitem(app.dependency_overrides, get_db, _override_get_db)
    monkeypatch.setitem(app.dependency_overrides, get_db_sync, _override_get_db_sync)
    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: TokenData(user_id=user_id, username="nb_user", role="player"),
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
        # Warm up Starlette middleware stack and SQLAlchemy mappers once
        warm_health = await client.get("/health")
        assert warm_health.status_code == 200
        yield {
            "client": client,
            "sync_engine": sync_engine,
            "sync_sessions": sync_sessions,
            "user_id": user_id,
            "world_id": world_id,
            "fed_id": fed_id,
        }

    await async_engine.dispose()
    sync_engine.dispose()


async def _measure_nonblocking(client: httpx.AsyncClient, action):
    """Run a 10 ms event-loop lag monitor and concurrent GET /health probes during action()."""
    # Finish collection of earlier fixtures before starting the latency clock.
    # A full cyclic collection alone can exceed the 100 ms budget on CI.
    gc.collect()
    stop = asyncio.Event()
    loop_lags_ms = []
    health_latencies_ms = []

    async def lag_monitor():
        interval = 0.010
        while not stop.is_set():
            t0 = time.perf_counter()
            await asyncio.sleep(interval)
            loop_lags_ms.append(max(0.0, (time.perf_counter() - t0 - interval) * 1000.0))

    async def health_prober():
        while not stop.is_set():
            t0 = time.perf_counter()
            resp = await client.get("/health")
            assert resp.status_code == 200
            health_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            await asyncio.sleep(0.015)

    m_task = asyncio.create_task(lag_monitor())
    h_task = asyncio.create_task(health_prober())
    await asyncio.sleep(0.025)

    result = await action()

    await asyncio.sleep(0.025)
    stop.set()
    await asyncio.gather(m_task, h_task)

    return result, max(loop_lags_ms, default=0.0), max(health_latencies_ms, default=0.0)


@pytest.mark.asyncio
async def test_auth_register_and_login_do_not_block_event_loop(isolated_env):
    client = isolated_env["client"]
    creds = {
        "email": f"reg-{uuid.uuid4().hex[:8]}@example.test",
        "username": f"reg_{uuid.uuid4().hex[:8]}",
        "password": "nonblocking-password-123",
    }

    async def do_register():
        resp = await client.post("/game/auth/register", json=creds)
        assert resp.status_code == 201, resp.text
        return resp

    _, reg_lag, reg_health = await _measure_nonblocking(client, do_register)
    assert reg_lag < 100.0, f"POST /game/auth/register blocked event loop: {reg_lag:.1f} ms"
    assert reg_health < 100.0, f"GET /health stalled during register: {reg_health:.1f} ms"

    async def do_concurrent_logins():
        responses = await asyncio.gather(*[
            client.post(
                "/game/auth/login",
                json={"username": creds["username"], "password": creds["password"]},
            )
            for _ in range(4)
        ])
        for resp in responses:
            assert resp.status_code == 200, resp.text
        return responses

    _, login_lag, login_health = await _measure_nonblocking(client, do_concurrent_logins)
    assert login_lag < 100.0, f"POST /game/auth/login blocked event loop: {login_lag:.1f} ms"
    assert login_health < 100.0, f"GET /health stalled during login: {login_health:.1f} ms"


@pytest.mark.asyncio
async def test_api_tags_does_not_block_event_loop(isolated_env, delayed_http_stub, monkeypatch):
    client = isolated_env["client"]
    monkeypatch.setenv("OPENAI_API_BASE", f"{delayed_http_stub}/v1")

    async def do_tags():
        resp = await client.get("/api/tags")
        assert resp.status_code == 200, resp.text
        assert resp.json() == ["stub-model"]
        return resp

    _, max_lag, max_health = await _measure_nonblocking(client, do_tags)
    assert max_lag < 100.0, f"GET /api/tags blocked event loop: {max_lag:.1f} ms"
    assert max_health < 100.0, f"GET /health stalled during /api/tags: {max_health:.1f} ms"


@pytest.mark.asyncio
async def test_list_world_shows_does_not_block_event_loop(isolated_env):
    client = isolated_env["client"]
    sync_engine = isolated_env["sync_engine"]
    world_id = isolated_env["world_id"]

    # Inject a 200ms delay into the first sync SQLAlchemy query on this engine
    # so any regression back to `async def` blocks the event loop for >=200ms.
    slept = {"done": False}

    def _slow_query(conn, cursor, statement, parameters, context, executemany):
        if not slept["done"]:
            slept["done"] = True
            time.sleep(0.20)

    event.listen(sync_engine, "before_cursor_execute", _slow_query)
    try:
        async def do_shows():
            resp = await client.get(f"/worlds/{world_id}/shows", params={"include_counts": True})
            assert resp.status_code == 200, resp.text
            assert resp.json()["counts"]["all"] == 15
            return resp

        _, max_lag, max_health = await _measure_nonblocking(client, do_shows)
        assert slept["done"] is True
        assert max_lag < 100.0, f"GET /worlds/{{id}}/shows blocked event loop: {max_lag:.1f} ms"
        assert max_health < 100.0, f"GET /health stalled during /shows: {max_health:.1f} ms"
    finally:
        event.remove(sync_engine, "before_cursor_execute", _slow_query)


@pytest.mark.asyncio
async def test_stop_advance_does_not_block_event_loop(isolated_env, monkeypatch):
    client = isolated_env["client"]
    world_id = isolated_env["world_id"]
    user_id = isolated_env["user_id"]

    async def _noop_publish(job):
        return None

    monkeypatch.setattr(websocket_hub, "publish_advance", _noop_publish)

    real_world_and_player = advance_routes._world_and_player

    def _slow_world_and_player(db, wid, user):
        time.sleep(0.20)
        return real_world_and_player(db, wid, user)

    monkeypatch.setattr(advance_routes, "_world_and_player", _slow_world_and_player)

    advance_jobs.reset()
    advance_jobs.start(world_id, user_id, 5, "2026-01-01")
    try:
        async def do_stop():
            resp = await client.post(f"/game/worlds/{world_id}/advance/stop")
            assert resp.status_code == 200, resp.text
            assert resp.json()["stop_requested"] is True
            return resp

        _, max_lag, max_health = await _measure_nonblocking(client, do_stop)
        assert max_lag < 100.0, f"POST /advance/stop blocked event loop: {max_lag:.1f} ms"
        assert max_health < 100.0, f"GET /health stalled during /advance/stop: {max_health:.1f} ms"
    finally:
        advance_jobs.reset()


@pytest.mark.asyncio
async def test_metrics_and_llm_health_do_not_block_event_loop(
    isolated_env, delayed_http_stub, monkeypatch
):
    client = isolated_env["client"]
    llm = LLMAbstraction(provider="ollama", api_base=delayed_http_stub)
    monkeypatch.setitem(app.dependency_overrides, get_llm_dependency, lambda: llm)
    monkeypatch.setitem(
        app.dependency_overrides,
        get_current_user,
        lambda: TokenData(user_id=isolated_env["user_id"], username="nb_user", role="admin"),
    )

    # Cold init via GET /metrics
    async def do_metrics():
        resp = await client.get("/metrics")
        assert resp.status_code == 200, resp.text
        assert resp.json()["llm_provider"] == "ollama"
        return resp

    _, metrics_lag, metrics_health = await _measure_nonblocking(client, do_metrics)
    assert metrics_lag < 100.0, f"GET /metrics blocked event loop: {metrics_lag:.1f} ms"
    assert metrics_health < 100.0, f"GET /health stalled during /metrics: {metrics_health:.1f} ms"

    # Warm probe via GET /health/llm
    async def do_health_llm():
        resp = await client.get("/health/llm")
        assert resp.status_code == 200, resp.text
        assert resp.json()["status"] == "healthy"
        return resp

    _, probe_lag, probe_health = await _measure_nonblocking(client, do_health_llm)
    assert probe_lag < 100.0, f"GET /health/llm blocked event loop: {probe_lag:.1f} ms"
    assert probe_health < 100.0, f"GET /health stalled during /health/llm: {probe_health:.1f} ms"


def test_provider_lock_not_held_during_validate_config_and_race_publishes_once(monkeypatch):
    """Verify _provider_lock is released before validate_config() I/O and racing
    cold initializers publish only the first winning provider and model.
    """
    both_in_validate = threading.Barrier(2, timeout=5.0)
    lock_held_during_validate = []
    created_instances = []
    llm_ref = {}

    class _SlowProbeProvider(LLMProviderBase):
        def __init__(self, model: str, **kwargs):
            idx = len(created_instances) + 1
            super().__init__(f"{model}-{idx}", **kwargs)
            created_instances.append(self)

        def validate_config(self) -> bool:
            # If _provider_lock is still held here, acquire(blocking=False) fails
            # AND the second thread would never reach the barrier (deadlock/timeout).
            acquired = llm_ref["llm"]._provider_lock.acquire(blocking=False)
            if acquired:
                llm_ref["llm"]._provider_lock.release()
            lock_held_during_validate.append(not acquired)
            both_in_validate.wait()
            return True

        def generate(self, messages, temperature=0.7, max_tokens=None, **kwargs):
            raise NotImplementedError

    monkeypatch.setitem(_PROVIDER_REGISTRY, "slow_probe_test", _SlowProbeProvider)
    llm = LLMAbstraction(provider="slow_probe_test", model="probe-model")
    llm_ref["llm"] = llm

    results = []
    errors = []

    def worker():
        try:
            results.append(llm.provider)
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    t1 = threading.Thread(target=worker)
    t2 = threading.Thread(target=worker)
    t1.start()
    t2.start()
    t1.join(timeout=5.0)
    t2.join(timeout=5.0)

    assert not errors, f"Unexpected errors during concurrent provider init: {errors}"
    assert len(results) == 2
    assert lock_held_during_validate == [False, False], (
        "_provider_lock must not be held during validate_config()"
    )
    assert results[0] is results[1], "All racing callers must receive the single published provider"
    assert llm.model == results[0].model
