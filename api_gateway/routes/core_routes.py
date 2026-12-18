"""
Core API routes extracted from main.py.

Handles agents, federations, engine control, scheduler, and monitoring
endpoints that were previously defined inline in the FastAPI app module.
"""

import logging
import os
from typing import List, Literal

from dataclasses import asdict
from fastapi import APIRouter, HTTPException, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from sqlalchemy.future import select

from models.entities import (
    Agent, AgentCreateData, AgentUpdateData,
    Federation, FederationCreateData, FederationUpdateData,
    AgentActionResponse, PrompterHintRequest,
)
from models.db_models import EngineRequestDB, NarrativeLogDB
from agent_service import crud
from agent_service.database import get_db, get_db_sync
from api_gateway.dependencies import get_engine_dependency, require_host_if_shared, require_world_write_access
from core_engine.prompt_builder import PromptBuilder
from api_gateway.logging_config import performance_monitor
from api_gateway.security import get_current_user, require_role, TokenData
from game_service import advance_jobs
from game_service.ppv_calendar_service import list_announced_ppvs, schedule_ppv, validate_ppv_announcement
from game_service.show_service import booked_segment_counts, create_ppv_show
from game_service.snapshot_service import get_world_lock
from game_service.world_service import get_player_for_user, lock_world_for_tick
from models.game_models import GameFederationDB, PPVEventDB, ShowDB, ShowSegmentDB, WorldDB

logger = logging.getLogger(__name__)

router = APIRouter()

# Most ticks one /engine/advance call may run (MAX_TICKS_PER_ADVANCE, default
# 100). The legacy engine is shared by every user on the server, so only an
# admin may advance it at all.
MAX_ADVANCE_TICKS = int(os.getenv("MAX_TICKS_PER_ADVANCE", "100"))


def _is_admin(user: TokenData) -> bool:
    return user.role == "admin"


def _require_self_or_admin(user: TokenData, owner_id: str, what: str) -> None:
    """A player may create only their own agents and federations."""
    if not _is_admin(user) and owner_id != user.user_id:
        raise HTTPException(status_code=403, detail=f"You can only create {what} for yourself.")


def _require_owner(user: TokenData, owner_id: str | None, what: str) -> None:
    """Changing an agent or federation is for its owner or an admin."""
    if not _is_admin(user) and owner_id != user.user_id:
        raise HTTPException(status_code=403, detail=f"Only the owner of this {what} can change it.")


# ---------------------------------------------------------------------------
# Agent Management
# ---------------------------------------------------------------------------

@router.post("/agents", summary="Create Agent", response_model=Agent, status_code=201, tags=["agents"])
async def create_agent_endpoint(
    request: Request, agent_data: AgentCreateData,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Creates a new LLM agent in the database."""
    _require_self_or_admin(current_user, agent_data.user_id, "agents")
    logger.info(f"Received request to create agent for user: {agent_data.user_id}")
    try:
        from models.entities import AgentConfig
        AgentConfig(**agent_data.llm_config)
    except Exception as e:
        logger.error(f"LLM Config validation error: {e}")
        raise HTTPException(status_code=422, detail=f"Invalid llm_config format: {e}")

    try:
        db_agent = await crud.create_agent(db=db, agent_data=agent_data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return db_agent


@router.get("/agents/{agent_id}", summary="Get Agent by ID", response_model=Agent, tags=["agents"])
async def get_agent_endpoint(
    agent_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves details for a specific agent by their ID."""
    db_agent = await crud.get_agent_by_id(db=db, agent_id=agent_id)
    if db_agent is None:
        raise HTTPException(status_code=404, detail=f"Agent with ID '{agent_id}' not found.")
    _require_owner(current_user, db_agent.user_id, "agent")
    return db_agent


@router.patch("/agents/{agent_id}", summary="Update Agent", response_model=Agent, tags=["agents"])
async def update_agent_endpoint(
    agent_id: str, update_data: AgentUpdateData,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Updates specific fields of an existing agent."""
    existing_agent = await crud.get_agent_by_id(db=db, agent_id=agent_id)
    if existing_agent is None:
        raise HTTPException(status_code=404, detail=f"Agent with ID '{agent_id}' not found.")
    _require_owner(current_user, existing_agent.user_id, "agent")
    if update_data.llm_config is not None:
        try:
            from models.entities import AgentConfig
            AgentConfig(**update_data.llm_config)
        except Exception as e:
            raise HTTPException(status_code=422, detail=f"Invalid llm_config format: {e}")

    try:
        updated_agent = await crud.update_agent(db=db, agent_id=agent_id, update_data=update_data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if updated_agent is None:
        raise HTTPException(status_code=404, detail=f"Agent with ID '{agent_id}' not found.")
    return updated_agent


@router.delete("/agents/{agent_id}", summary="Delete Agent", status_code=204, tags=["agents"])
async def delete_agent_endpoint(
    agent_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Deletes an agent from the database."""
    existing_agent = await crud.get_agent_by_id(db=db, agent_id=agent_id)
    if not existing_agent:
        raise HTTPException(status_code=404, detail=f"Agent with ID '{agent_id}' not found.")
    _require_owner(current_user, existing_agent.user_id, "agent")
    await crud.delete_agent(db=db, agent_id=agent_id)
    return None


# ---------------------------------------------------------------------------
# Federation Management
# ---------------------------------------------------------------------------

@router.get("/federations", summary="List All Federations", response_model=List[Federation], tags=["federations"])
async def list_federations_endpoint(
    skip: int = 0, limit: int = 100,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves federations owned by the caller (or all federations for admins), with optional pagination."""
    owner_user_id = None if _is_admin(current_user) else current_user.user_id
    return await crud.get_federations(db=db, skip=skip, limit=limit, owner_user_id=owner_user_id)


@router.post("/federations",
             summary="Create Federation",
             response_model=Federation,
             status_code=201,
             tags=["federations"])
async def create_federation_endpoint(
    fed_data: FederationCreateData,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Creates a new Wrestling Federation."""
    _require_self_or_admin(current_user, fed_data.owner_user_id, "federations")
    try:
        db_federation = await crud.create_federation(db=db, fed_data=fed_data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    return db_federation


@router.get("/federations/{federation_id}",
            summary="Get Federation by ID",
            response_model=Federation,
            tags=["federations"])
async def get_federation_endpoint(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves details for a specific federation by its ID."""
    db_federation = await crud.get_federation_by_id(db=db, federation_id=federation_id)
    if db_federation is None:
        raise HTTPException(status_code=404, detail=f"Federation with ID '{federation_id}' not found.")
    _require_owner(current_user, db_federation.owner_user_id, "federation")
    return db_federation


@router.get(
    "/federations/{federation_id}/agents",
    summary="List Agents in Federation",
    response_model=List[Agent],
    tags=["federations"],
)
async def list_agents_in_federation_endpoint(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Retrieves all agents belonging to a specific federation."""
    db_federation = await crud.get_federation_by_id(db=db, federation_id=federation_id)
    if db_federation is None:
        raise HTTPException(status_code=404, detail=f"Federation with ID '{federation_id}' not found.")
    _require_owner(current_user, db_federation.owner_user_id, "federation")
    return await crud.get_agents_by_federation_id(db=db, federation_id=federation_id)


@router.patch("/federations/{federation_id}", summary="Update Federation",
              response_model=Federation, tags=["federations"])
async def update_federation_endpoint(
        federation_id: str,
        update_data: FederationUpdateData,
        current_user: TokenData = Depends(get_current_user),
        db: AsyncSession = Depends(get_db)):
    """Updates specific fields of an existing federation."""
    existing = await crud.get_federation_by_id(db=db, federation_id=federation_id)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"Federation with ID '{federation_id}' not found.")
    _require_owner(current_user, existing.owner_user_id, "federation")
    try:
        updated_federation = await crud.update_federation(db=db, federation_id=federation_id, update_data=update_data)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    if updated_federation is None:
        raise HTTPException(status_code=404, detail=f"Federation with ID '{federation_id}' not found.")
    return updated_federation


@router.delete("/federations/{federation_id}", summary="Delete Federation", status_code=204, tags=["federations"])
async def delete_federation_endpoint(
    federation_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Deletes a federation. Requires the federation to be empty of agents."""
    existing = await crud.get_federation_by_id(db=db, federation_id=federation_id)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Federation with ID '{federation_id}' not found.")
    _require_owner(current_user, existing.owner_user_id, "federation")

    deleted = await crud.delete_federation(db=db, federation_id=federation_id)
    if not deleted:
        agents = await crud.get_agents_by_federation_id(db, federation_id)
        if agents:
            raise HTTPException(
                status_code=409,
                detail=f"Federation {federation_id} cannot be deleted because it still contains agents.",
            )
        raise HTTPException(status_code=500, detail="Failed to delete federation from database.")
    return None


# ---------------------------------------------------------------------------
# Agent Interaction
# ---------------------------------------------------------------------------

@router.post("/agents/{agent_id}/actions", summary="Submit Agent Action", status_code=202, tags=["agents"])
async def submit_agent_action(
    agent_id: str, action_response: AgentActionResponse,
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Endpoint for an agent to submit its chosen action in response to an event."""
    from models.db_models import AgentActionLogDB

    db_agent = await crud.get_agent_by_id(db=db, agent_id=agent_id)
    if not db_agent:
        raise HTTPException(status_code=404, detail=f"Agent with ID '{agent_id}' not found.")
    _require_owner(current_user, db_agent.user_id, "agent")

    if action_response.target_agent_id:
        db_target = await crud.get_agent_by_id(db=db, agent_id=action_response.target_agent_id)
        if not db_target:
            raise HTTPException(status_code=404,
                                detail=f"Target agent with ID '{action_response.target_agent_id}' not found.")

    db.add(AgentActionLogDB(
        event_id=action_response.event_id,
        agent_id=agent_id,
        target_agent_id=action_response.target_agent_id,
        chosen_action_id=action_response.chosen_action_id,
        commentary=action_response.commentary,
        intensity=action_response.intensity,
    ))
    await db.commit()

    return {
        "message": "Action received and accepted for processing.",
        "event_id": action_response.event_id,
        "chosen_action": action_response.chosen_action_id,
    }


@router.post("/agents/{agent_id}/subscribe", summary="Subscribe Agent to Events", tags=["agents"])
async def subscribe_agent(
    agent_id: str, webhook_url: str = Query(...),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    db_agent = await crud.get_agent_by_id(db=db, agent_id=agent_id)
    if not db_agent:
        raise HTTPException(status_code=404, detail=f"Agent with ID '{agent_id}' not found.")
    _require_owner(current_user, db_agent.user_id, "agent")
    db_agent.webhook_url = webhook_url
    await db.commit()
    return {"message": f"Agent {agent_id} subscribed to webhook: {webhook_url}"}


@router.post("/federations/{federation_id}/subscribe", summary="Subscribe to Federation Events", tags=["federations"])
async def subscribe_federation(
    federation_id: str, webhook_url: str = Query(...),
    current_user: TokenData = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    db_federation = await crud.get_federation_by_id(db=db, federation_id=federation_id)
    if not db_federation:
        raise HTTPException(status_code=404, detail=f"Federation with ID '{federation_id}' not found.")
    _require_owner(current_user, db_federation.owner_user_id, "federation")
    db_federation.webhook_url = webhook_url
    await db.commit()
    return {"message": f"Federation {federation_id} subscribed to webhook: {webhook_url}"}


# ---------------------------------------------------------------------------
# Engine Control
# ---------------------------------------------------------------------------

@router.post("/engine/advance", summary="Advance Simulation Ticks", tags=["engine"])
async def advance_engine(
        n_ticks: int = Query(
            1,
            ge=1,
            le=MAX_ADVANCE_TICKS,
            description=f"Number of ticks to advance (at most {MAX_ADVANCE_TICKS})"),
        current_user: TokenData = Depends(require_role("admin")),
        engine=Depends(get_engine_dependency)):
    """Advance the shared legacy engine by n_ticks ticks. Admin only."""
    try:
        results = await engine.run_ticks(n_ticks)
        return [asdict(r) for r in results]
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(f"Failed to advance engine: {e}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/engine/requests", summary="List Engine Requests", tags=["engine"])
async def list_engine_requests(
    limit: int = 10,
    current_user: TokenData = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Show persisted engine requests."""
    result = await db.execute(
        select(EngineRequestDB).order_by(EngineRequestDB.due_tick.desc()).limit(limit)
    )
    requests = result.scalars().all()
    return [
        {
            "request_id": r.request_id,
            "agent_id": r.agent_id,
            "due_tick": r.due_tick,
            "status": r.status,
            "created_at": r.created_at.isoformat(),
        }
        for r in requests
    ]


@router.get("/engine/narrative", summary="List Narrative Logs", tags=["engine"])
async def list_narrative_logs(
    limit: int = Query(100, ge=1, le=1000),
    current_user: TokenData = Depends(require_role("admin")),
    db: AsyncSession = Depends(get_db),
):
    """Retrieve recent narrative log entries."""
    result = await db.execute(
        select(NarrativeLogDB).order_by(NarrativeLogDB.created_at.desc()).limit(limit)
    )
    logs = result.scalars().all()
    return [
        {
            "id": log.id,
            "tick_id": log.tick_id,
            "time_index": log.time_index,
            "agent_id": log.agent_id,
            "role": log.role,
            "description": log.description,
            "created_at": log.created_at.isoformat(),
        }
        for log in logs
    ]


@router.get("/engine/debug", summary="Engine Debug Info", tags=["engine"])
async def engine_debug(
    current_user: TokenData = Depends(require_role("admin")),
    eng=Depends(get_engine_dependency),
):
    """Return engine and database status. Only available in debug mode."""
    debug_enabled = os.getenv("DEBUG_MODE", "false").lower() == "true"
    if not debug_enabled:
        raise HTTPException(status_code=404, detail="Endpoint not found")

    from agent_service.database import engine as db_engine
    from sqlalchemy import inspect

    async with db_engine.connect() as conn:
        tables = await conn.run_sync(lambda sync_conn: inspect(sync_conn).get_table_names())
    return {
        "tables": tables,
        "engine_state": {
            "current_tick": eng.state.current_tick,
            "pending_requests": len(await eng.get_pending_requests()),
        },
    }


@router.post("/prompter/hints", summary="Prompter Hints", tags=["engine"])
async def prompter_hints(
    request: PrompterHintRequest,
    current_user: TokenData = Depends(require_role("admin")),
    eng=Depends(get_engine_dependency),
):
    """Accepts promoter hints for the shared legacy engine, stores them, and builds LLM prompt. Admin only."""
    eng.set_hints(request.hints)
    prompt = PromptBuilder.build_prompt(request.context, request.hints)
    return prompt


# ---------------------------------------------------------------------------
# Monitoring & Health
# ---------------------------------------------------------------------------

@router.get("/health", tags=["health"])
async def health_check():
    """Enhanced health check endpoint."""
    from datetime import datetime, timezone
    return {
        "status": "ok",
        "version": "0.2.0",
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "database": "connected",
        "engine_initialized": True,
        "services": {"api": "up", "database": "connected", "engine": "initialized"},
    }


@router.get("/metrics/performance", tags=["monitoring"], summary="Performance Metrics")
async def get_performance_metrics(current_user: TokenData = Depends(require_role("admin"))):
    """Get performance metrics for API endpoints.

    Distinct path from GET /metrics (metrics_routes.py's system-wide
    snapshot — LLM budget/circuit breaker/websocket stats) — the two
    used to collide on the same path, silently shadowing one handler.
    """
    from datetime import datetime, timezone
    return {
        "endpoints": performance_monitor.get_metrics(),
        "timestamp": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


@router.post("/metrics/performance/reset", tags=["monitoring"], summary="Reset Metrics")
async def reset_performance_metrics(current_user: TokenData = Depends(require_role("admin"))):
    """Reset the server-wide performance metrics. Admin only."""
    performance_monitor.reset_metrics()
    return {"message": "Metrics reset successfully"}


@router.get("/api/tags", summary="List available LLM models from proxy", tags=["engine"])
async def list_proxy_models(current_user: TokenData = Depends(get_current_user)):
    """Fetch model IDs from the local LLM proxy."""
    base = os.getenv("OPENAI_API_BASE", "http://127.0.0.1:11434/v1")
    url = f"{base.rstrip('/')}/models"
    try:
        import httpx
        resp = httpx.get(url)
        resp.raise_for_status()
        return [m.get("id") for m in resp.json().get("data", [])]
    except Exception as e:
        logger.error(f"Error fetching models from {url}: {e}")
        raise HTTPException(status_code=500, detail=f"Error fetching models: {e}")


# ---------------------------------------------------------------------------
# Auto-Scheduler
# ---------------------------------------------------------------------------

class SchedulerConfig(BaseModel):
    interval_seconds: float = 60.0


def _require_scheduler_world_member(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> None:
    try:
        get_player_for_user(db, current_user.user_id, world_id)
    except ValueError:
        raise HTTPException(status_code=403, detail="No player in this world")
    require_host_if_shared(db, current_user, world_id, "pause or resume the clock")


@router.get("/scheduler/status", summary="Get auto-scheduler status", tags=["engine"])
async def scheduler_status(current_user: TokenData = Depends(require_role("admin"))):
    from game_service.auto_scheduler import scheduler as auto_scheduler
    return auto_scheduler.status()


@router.post(
    "/scheduler/start", summary="Start auto-scheduler", tags=["engine"],
    dependencies=[Depends(require_role("admin"))],
)
async def scheduler_start(config: SchedulerConfig = SchedulerConfig()):
    from game_service.auto_scheduler import scheduler as auto_scheduler
    await auto_scheduler.start(interval_seconds=config.interval_seconds)
    return auto_scheduler.status()


@router.post(
    "/scheduler/stop", summary="Stop auto-scheduler", tags=["engine"],
    dependencies=[Depends(require_role("admin"))],
)
async def scheduler_stop():
    from game_service.auto_scheduler import scheduler as auto_scheduler
    await auto_scheduler.stop()
    return auto_scheduler.status()


@router.post(
    "/scheduler/interval", summary="Change tick interval", tags=["engine"],
    dependencies=[Depends(require_role("admin"))],
)
async def scheduler_set_interval(config: SchedulerConfig):
    from game_service.auto_scheduler import scheduler as auto_scheduler
    auto_scheduler.set_interval(config.interval_seconds)
    return auto_scheduler.status()


@router.post(
    "/scheduler/pause/{world_id}", summary="Pause a world", tags=["engine"],
    dependencies=[Depends(_require_scheduler_world_member)],
)
async def scheduler_pause_world(world_id: str):
    from game_service.auto_scheduler import scheduler as auto_scheduler
    auto_scheduler.pause_world(world_id)
    return {"paused": world_id}


@router.post(
    "/scheduler/resume/{world_id}", summary="Resume a world", tags=["engine"],
    dependencies=[Depends(_require_scheduler_world_member)],
)
async def scheduler_resume_world(world_id: str):
    from game_service.auto_scheduler import scheduler as auto_scheduler
    auto_scheduler.resume_world(world_id)
    return {"resumed": world_id}


@router.get("/worlds/{world_id}/shows", summary="List all shows in a world", tags=["engine"])
async def list_world_shows(
    world_id: str,
    limit: int = Query(50, ge=1, le=200),
    completed_only: bool = False,
    offset: int = Query(0, ge=0),
    status: Literal["all", "completed", "upcoming"] | None = None,
    include_counts: bool = False,
    federation_id: str | None = None,
    booked_only: bool = False,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List world shows. Opt in to counts for all tabs with `include_counts`."""
    scope_filters = [ShowDB.world_id == world_id]
    if federation_id is not None:
        federation = db.query(GameFederationDB.id).filter_by(id=federation_id, world_id=world_id).first()
        if federation is None:
            raise HTTPException(status_code=400, detail="Federation not found in this world")
        scope_filters.append(ShowDB.federation_id == federation_id)
    if booked_only:
        scope_filters.append(ShowDB.segments.any(ShowSegmentDB.slot.is_(None)))

    query = db.query(ShowDB).filter(*scope_filters)
    if status == "completed" or (status is None and completed_only):
        query = query.filter(ShowDB.is_completed.is_(True))
    elif status == "upcoming":
        query = query.filter(ShowDB.is_completed.is_not(True), ShowDB.is_canceled.is_(False))
    shows = query.order_by(ShowDB.game_date.desc(), ShowDB.id.desc()).offset(offset).limit(limit).all()

    fed_names = {
        f.id: f.name for f in db.query(GameFederationDB).filter(
            GameFederationDB.id.in_({s.federation_id for s in shows}),
        ).all()
    }
    booked = booked_segment_counts(db, [show.id for show in shows])
    results = []
    for show in shows:
        results.append({
            "id": show.id,
            "name": show.name,
            "show_type": show.show_type,
            "venue": show.venue,
            "region": show.region,
            "venue_cost": show.venue_cost,
            "capacity": show.capacity,
            "attendance": show.attendance,
            "game_date": show.game_date,
            "is_completed": show.is_completed,
            "is_canceled": show.is_canceled,
            "overall_rating": show.overall_rating,
            "tv_rating": show.tv_rating,
            "gate_revenue": show.gate_revenue,
            "ppv_buys": show.ppv_buys,
            "federation_id": show.federation_id,
            "federation_name": fed_names.get(show.federation_id, "Unknown"),
            "booked_segments": booked.get(show.id, 0),
        })
    if not include_counts:
        return results

    status_counts = db.query(ShowDB.is_completed, ShowDB.is_canceled, func.count()).filter(*scope_filters).group_by(
        ShowDB.is_completed, ShowDB.is_canceled,
    ).all()
    total = sum(count for _, _, count in status_counts)
    completed = sum(count for is_completed, _, count in status_counts if is_completed)
    upcoming = sum(count for is_completed, is_canceled, count in status_counts if not is_completed and not is_canceled)
    return {
        "shows": results,
        "counts": {"all": total, "completed": completed, "upcoming": upcoming},
    }


class PPVCalendarEdit(BaseModel):
    name: str
    scheduled_date: str


class PPVCalendarCreate(PPVCalendarEdit):
    theme: str | None = None


@router.get("/worlds/{world_id}/ppv-calendar", tags=["engine"])
def get_world_ppv_calendar(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """List announced PPVs that don't yet have a show."""
    world = db.get(WorldDB, world_id)
    if not world:
        raise HTTPException(status_code=404, detail="World not found")
    return {"current_game_date": world.current_game_date, "events": list_announced_ppvs(db, world)}


@router.post("/worlds/{world_id}/federations/{federation_id}/ppv-calendar", status_code=201, tags=["engine"])
def add_world_ppv(
    world_id: str,
    federation_id: str,
    data: PPVCalendarCreate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Announce a PPV on a promoter's calendar."""
    require_world_write_access(db, current_user, world_id, federation_id)
    world = lock_world_for_tick(db, world_id)
    if not world:
        raise HTTPException(status_code=404, detail="World not found")
    try:
        event = schedule_ppv(db, world, federation_id, data.name, data.theme, data.scheduled_date)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    event_id = event.id
    db.commit()
    return {"id": event_id}


def _lock_ppv_entry(
    db: Session, world_id: str, federation_id: str, ppv_id: str,
) -> tuple[WorldDB, PPVEventDB, GameFederationDB]:
    world = lock_world_for_tick(db, world_id)
    if world is None:
        raise HTTPException(status_code=404, detail="World not found")
    row = db.query(PPVEventDB, GameFederationDB).join(
        GameFederationDB, GameFederationDB.id == PPVEventDB.federation_id,
    ).filter(
        PPVEventDB.id == ppv_id, PPVEventDB.world_id == world_id,
        PPVEventDB.federation_id == federation_id, GameFederationDB.world_id == world_id,
    ).one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="PPV not found")
    event, federation = row
    return world, event, federation


def _lock_unlinked_ppv(
    db: Session, world_id: str, federation_id: str, ppv_id: str,
) -> tuple[WorldDB, PPVEventDB]:
    world, event, _ = _lock_ppv_entry(db, world_id, federation_id, ppv_id)
    if event.show_id is not None:
        raise HTTPException(status_code=409, detail="This PPV already has a linked show card")
    if event.is_completed or event.scheduled_date <= world.current_game_date:
        raise HTTPException(status_code=400, detail="This PPV is no longer upcoming")
    if advance_jobs.is_busy(world_id):
        raise HTTPException(
            status_code=409, detail="The world is already advancing. Wait for it to finish, or stop it.",
        )
    return world, event


@router.patch("/worlds/{world_id}/federations/{federation_id}/ppv-calendar/{ppv_id}", tags=["engine"])
def edit_world_ppv(
    world_id: str,
    federation_id: str,
    ppv_id: str,
    data: PPVCalendarEdit,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Rename or reschedule an unlinked PPV announcement."""
    require_world_write_access(db, current_user, world_id, federation_id)
    with get_world_lock(world_id):
        world, event = _lock_unlinked_ppv(db, world_id, federation_id, ppv_id)
        try:
            name = validate_ppv_announcement(
                db, world, federation_id, data.name, data.scheduled_date, exclude_event_id=event.id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if event.is_crown_jewel and data.scheduled_date[:4] != event.scheduled_date[:4]:
            raise HTTPException(status_code=400, detail="A crown jewel PPV must stay in its calendar year")
        event.name = name
        event.scheduled_date = data.scheduled_date
        db.commit()
    return {"id": ppv_id}


@router.delete("/worlds/{world_id}/federations/{federation_id}/ppv-calendar/{ppv_id}", status_code=204, tags=["engine"])
def withdraw_world_ppv(
    world_id: str,
    federation_id: str,
    ppv_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Remove an unlinked PPV announcement."""
    require_world_write_access(db, current_user, world_id, federation_id)
    with get_world_lock(world_id):
        _, event = _lock_unlinked_ppv(db, world_id, federation_id, ppv_id)
        db.delete(event)
        db.commit()


@router.post("/worlds/{world_id}/federations/{federation_id}/ppv-calendar/{ppv_id}/show", tags=["engine"])
def open_ppv_show(
    world_id: str,
    federation_id: str,
    ppv_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
):
    """Get or create the show behind a specific PPV calendar entry."""
    require_world_write_access(db, current_user, world_id, federation_id)
    world, event, federation = _lock_ppv_entry(db, world_id, federation_id, ppv_id)
    if event.show_id:
        show = db.query(ShowDB).filter_by(id=event.show_id, world_id=world_id, federation_id=federation_id).one_or_none()
        if show is None:
            raise HTTPException(status_code=404, detail="Show not found")
    elif event.is_completed or event.scheduled_date <= world.current_game_date:
        raise HTTPException(status_code=400, detail="This PPV is no longer available for booking")
    else:
        show = create_ppv_show(db, federation, event)
    show_id = show.id
    db.commit()
    return {"id": show_id}
