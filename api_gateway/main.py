"""
LLMFed API Gateway — application factory and middleware setup.

Route handlers live in ``api_gateway/routes/`` and ``api_gateway/game_routes.py``.
This module wires them together with middleware, error handling, and CORS.
"""

from contextlib import asynccontextmanager

from api_gateway.websocket_hub import (
    websocket_endpoint, user_websocket_endpoint, start_reaper, stop_reaper, manager,
)
from api_gateway.routes.metrics_routes import router as metrics_router
from api_gateway.routes.core_routes import router as core_router
from api_gateway.routes.mcp_routes import router as mcp_router
from api_gateway.game_routes import router as game_router
from api_gateway.web_app import serve_web_app, wants_page, web_page
from api_gateway.logging_config import setup_logging, logging_middleware
from api_gateway.error_handlers import register_error_handlers
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from slowapi import Limiter, _rate_limit_exceeded_handler
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi import Depends, FastAPI, Request, WebSocket
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry import trace
from redis import asyncio as aioredis
from fastapi_cache.backends.redis import RedisBackend
from fastapi_cache import FastAPICache
import os
import sys
import logging

# Ensure project root is on sys.path for all internal imports
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from api_gateway.security import TokenData, WS_AUTH_SUBPROTOCOL, get_websocket_user, validate_production_config

# Setup OpenTelemetry. Spans are printed to the console only when
# LLMFED_TRACE_CONSOLE is on, so tests and normal runs stay quiet.
provider = TracerProvider()
if os.getenv("LLMFED_TRACE_CONSOLE", "").lower() in ("1", "true", "yes"):
    provider.add_span_processor(BatchSpanProcessor(ConsoleSpanExporter()))
trace.set_tracer_provider(provider)
tracer = trace.get_tracer(__name__)

# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------
log_level = os.getenv("LOG_LEVEL", "INFO")
use_json_logging = os.getenv("JSON_LOGGING", "false").lower() == "true"
setup_logging(log_level=log_level, use_json=use_json_logging)

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Lifespan — startup and graceful shutdown (replaces deprecated on_event)
# ---------------------------------------------------------------------------


def credit_stored_tag_partner_wins() -> None:
    """Correct tag matches stored before both winning partners were credited."""
    from agent_service.database import SessionLocal
    from game_service.maintenance_service import credit_tag_team_partners
    try:
        with SessionLocal() as db:
            credit_tag_team_partners(db)
    except Exception as e:
        logger.warning("Tag partner win backfill skipped: %s", e)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup and shutdown lifecycle."""
    # --- Startup ---
    validate_production_config()
    credit_stored_tag_partner_wins()
    start_reaper()
    from game_service import league_clock_watcher, notification_watcher
    league_clock_watcher.start()
    notification_watcher.start()

    # Setup Redis Cache
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    try:
        redis = aioredis.from_url(redis_url, encoding="utf8", decode_responses=True)
        FastAPICache.init(RedisBackend(redis), prefix="fastapi-cache")
    except Exception as e:
        logger.warning(f"Failed to connect to redis, caching disabled: {e}")

    logger.info("LLMFed API started")
    yield
    # --- Shutdown ---
    logger.info("LLMFed API shutting down …")
    # Stop the WebSocket stale-connection reaper and the league clock check
    stop_reaper()
    await league_clock_watcher.stop()
    await notification_watcher.stop()
    # Close all active WebSocket connections cleanly
    for world_id in list(manager.active_connections):
        for ws in list(manager.active_connections.get(world_id, [])):
            try:
                await ws.close(code=1001, reason="server shutting down")
            except Exception:
                pass
    for user_id in list(manager.user_connections):
        for ws in list(manager.user_connections.get(user_id, [])):
            try:
                await ws.close(code=1001, reason="server shutting down")
            except Exception:
                pass
    # Dispose the SQLAlchemy connection pool
    try:
        from agent_service.database import engine as db_engine
        await db_engine.dispose()
        logger.info("Database connection pool disposed")
    except Exception as e:
        logger.warning("Error disposing database pool: %s", e)
    logger.info("Shutdown complete")


# ---------------------------------------------------------------------------
# Application
# ---------------------------------------------------------------------------
limiter = Limiter(key_func=get_remote_address)

app = FastAPI(
    title="LLMFed API",
    description="""
# LLMFed - Federated Learning Management System

An AI-powered wrestling federation simulator featuring autonomous LLM agents.

## Features

* **Multi-Agent AI System**: Six distinct agent roles
* **Tick-Based Simulation**: Discrete time-step processing
* **LLM Integration**: Support for multiple providers
* **Dynamic Storytelling**: Emergent narratives
* **Security**: JWT auth, rate limiting, CORS
* **Monitoring**: Built-in performance tracking

## Authentication

Most endpoints require JWT authentication. Get your token from `/auth/token`.

## Rate Limiting

- Root endpoint: 100 requests/minute
- Agent creation: 10 requests/minute
- Other endpoints: Configurable per endpoint
    """,
    version="0.2.0",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_tags=[
        {"name": "health", "description": "Health check endpoints"},
        {"name": "federations", "description": "Federation management operations"},
        {"name": "agents", "description": "Agent management operations"},
        {"name": "engine", "description": "Simulation engine control"},
        {"name": "monitoring", "description": "Performance monitoring"},
    ],
)

# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Core engine instance, used by core_routes.py's
# engine/debug, prompter/hints, and engine/advance endpoints via
# get_engine_dependency / request.app.state.engine.
from core_engine.engine import create_engine  # noqa: E402
app.state.engine = create_engine()
# Wire the engine's LLM into app state so get_llm_dependency (metrics/health) receives it.
app.state.llm = app.state.engine.llm_client

ALLOWED_ORIGINS = os.getenv(
    "CORS_ORIGINS",
    "http://localhost:3000,http://localhost:8091",
).split(",")

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH"],
    allow_headers=["*"],
    expose_headers=["X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset", "X-Request-ID"],
)

ALLOWED_HOSTS = os.getenv("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)

app.middleware("http")(logging_middleware)


@app.middleware("http")
async def add_security_headers(request: Request, call_next):
    """Add security headers to all responses."""
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["X-XSS-Protection"] = "1; mode=block"
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers.setdefault("Content-Security-Policy", "default-src 'self'")
    return response


# ---------------------------------------------------------------------------
# Error handlers
# ---------------------------------------------------------------------------
register_error_handlers(app)

# ---------------------------------------------------------------------------
# Routers
# ---------------------------------------------------------------------------
app.include_router(game_router)
app.include_router(core_router)
app.include_router(metrics_router)
app.include_router(mcp_router)


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------
@app.websocket("/ws/user")
async def ws_user_alerts(websocket: WebSocket, user: TokenData = Depends(get_websocket_user)):
    offered = websocket.scope.get("subprotocols", [])
    await user_websocket_endpoint(
        websocket, user.user_id, WS_AUTH_SUBPROTOCOL if WS_AUTH_SUBPROTOCOL in offered else None,
    )


@app.websocket("/ws/{world_id}")
async def ws_world_feed(websocket: WebSocket, world_id: str, user: TokenData = Depends(get_websocket_user)):
    offered = websocket.scope.get("subprotocols", [])
    await websocket_endpoint(
        websocket, world_id, WS_AUTH_SUBPROTOCOL if WS_AUTH_SUBPROTOCOL in offered else None,
        user_id=user.user_id, is_admin=user.role == "admin",
    )


# ---------------------------------------------------------------------------
# Root (rate-limited)
# ---------------------------------------------------------------------------
@app.get("/", summary="Root endpoint", tags=["health"])
@limiter.limit("100/minute")
def read_root(request: Request):
    page = web_page(request) if wants_page(request) else None
    return page or {"message": "Welcome to the LLMFed API"}


# Anything no route above answers: the built web app, when there is one
serve_web_app(app)


# ---------------------------------------------------------------------------
# Entrypoint
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    import uvicorn
    logger.info("Starting LLMFed API server...")
    uvicorn.run("api_gateway.main:app", host="0.0.0.0", port=8091, reload=True)
