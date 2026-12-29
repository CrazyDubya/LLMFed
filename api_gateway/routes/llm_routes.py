"""Per-world LLM settings and spend: mode, daily budget and usage ledger."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_host_if_shared, require_world_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy, spend_forecast_service
from game_service.world_service import get_world

router = APIRouter(prefix="/game", tags=["game-llm"])


class LLMSettingsUpdate(BaseModel):
    """Fields left out keep their current value."""

    mode: Optional[str] = Field(default=None, description="off, key_moments or full")
    daily_budget_usd: Optional[float] = Field(default=None, ge=0)
    clear_daily_budget: bool = Field(
        default=False, description="Remove the daily cap, where the server allows it (daily_budget_usd is ignored)",
    )
    overrides: Optional[Dict[str, bool]] = None
    big_nights: Optional[Literal["yours", "all", "none"]] = Field(
        default=None, description="Which pay-per-views part of the budget is saved for")
    big_night_share: Optional[float] = Field(default=None, ge=0, le=llm_policy.MAX_BIG_NIGHT_SHARE)


def _world_or_404(db: Session, world_id: str):
    try:
        return get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/worlds/{world_id}/llm-settings")
def api_get_llm_settings(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    require_world_read_access(db, current_user, world_id)
    world = _world_or_404(db, world_id)
    return {
        "world_id": world.id,
        "settings": llm_policy.get_settings(world),
        "modes": list(llm_policy.MODES),
        "features": list(llm_policy.FEATURES),
        "key_moment_features": sorted(llm_policy.KEY_MOMENT_FEATURES),
        "server_enabled": llm_policy.env_enabled(),
    }


@router.put("/worlds/{world_id}/llm-settings")
def api_update_llm_settings(
    world_id: str,
    data: LLMSettingsUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _world_or_404(db, world_id)
    require_world_write_access(db, current_user, world_id)
    require_host_if_shared(db, current_user, world_id, "change AI settings")

    if data.mode is not None and data.mode not in llm_policy.MODES:
        raise HTTPException(
            status_code=422, detail=f"mode must be one of {', '.join(llm_policy.MODES)}",
        )
    unknown = sorted(set(data.overrides or {}) - set(llm_policy.FEATURES))
    if unknown:
        raise HTTPException(status_code=422, detail=f"unknown features: {', '.join(unknown)}")

    most = llm_policy.world_budget_max()
    if most is not None and (data.clear_daily_budget or (data.daily_budget_usd or 0) > most):
        raise HTTPException(status_code=422, detail=f"A world on this server can spend at most ${most:.2f} a day on AI.")

    settings = llm_policy.get_settings(world)
    if data.mode is not None:
        settings["mode"] = data.mode
    if data.clear_daily_budget:
        settings["daily_budget_usd"] = None
    elif data.daily_budget_usd is not None:
        settings["daily_budget_usd"] = data.daily_budget_usd
    if data.overrides is not None:
        settings["overrides"] = data.overrides
    if data.big_nights is not None:
        settings["big_nights"] = data.big_nights
    if data.big_night_share is not None:
        settings["big_night_share"] = data.big_night_share
    saved = llm_policy.set_settings(world, settings)
    db.commit()
    return {"world_id": world.id, "settings": saved, "server_enabled": llm_policy.env_enabled()}


@router.get("/worlds/{world_id}/llm-usage")
def api_get_llm_usage(
    world_id: str,
    days: int = 7,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    require_world_read_access(db, current_user, world_id)
    world = _world_or_404(db, world_id)
    if days < 1 or days > llm_policy.USAGE_HISTORY_DAYS:
        raise HTTPException(
            status_code=400, detail=f"days must be 1-{llm_policy.USAGE_HISTORY_DAYS}",
        )
    return llm_policy.usage_report(db, world, days=days)


@router.get("/worlds/{world_id}/llm-spend-forecast")
def api_llm_spend_forecast(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    """About what the next advance will spend on the LLM, and whether it passes today's budget."""
    require_world_read_access(db, current_user, world_id)
    world = _world_or_404(db, world_id)
    return spend_forecast_service.forecast(db, world)
