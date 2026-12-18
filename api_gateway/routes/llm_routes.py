"""Per-world LLM settings, BYOK / managed subscription provider setup, and spend."""

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from agent_service.database import get_db_sync
from api_gateway.dependencies import require_host_if_shared, require_world_read_access, require_world_write_access
from api_gateway.security import TokenData, get_current_user
from game_service import llm_policy
from game_service.world_service import get_world
from llm_abstraction.provider import LLMAbstraction, invalidate_world_llm
from llm_abstraction.secrets import decrypt_secret, encrypt_secret, mask_api_key, redact_secrets
from llm_abstraction.subscriptions import list_subscription_tiers, resolve_tier
from models.core_models import WorldLLMProviderDB

router = APIRouter(prefix="/game", tags=["game-llm"])


class LLMSettingsUpdate(BaseModel):
    """Fields left out keep their current value."""

    mode: Optional[str] = Field(default=None, description="off, key_moments or full")
    daily_budget_usd: Optional[float] = Field(default=None, ge=0)
    clear_daily_budget: bool = Field(
        default=False, description="Remove the daily cap (daily_budget_usd is ignored)",
    )
    overrides: Optional[Dict[str, bool]] = None


class LLMProviderUpdate(BaseModel):
    """Per-world provider configuration: server_default, managed subscription, or BYOK."""

    access_mode: str = Field(default="byok", description="server_default, managed, or byok")
    subscription_tier: Optional[str] = Field(default=None, description="starter, pro, or studio")
    provider: Optional[str] = Field(default=None, description="anthropic, openai, gemini, or ollama")
    model: Optional[str] = Field(default=None, max_length=100)
    api_base: Optional[str] = Field(default=None, max_length=255)
    api_key: Optional[str] = Field(default=None, max_length=512)
    clear_api_key: bool = Field(default=False)


class LLMProviderTestRequest(BaseModel):
    """Optional candidate config to test; omitted fields fall back to the world's saved config."""

    access_mode: Optional[str] = None
    subscription_tier: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    api_base: Optional[str] = None
    api_key: Optional[str] = None


def _world_or_404(db: Session, world_id: str):
    try:
        return get_world(db, world_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


def _clean_optional_str(value: Optional[str], max_len: int = 255) -> Optional[str]:
    if value is None:
        return None
    cleaned = value.strip()
    return cleaned[:max_len] if cleaned else None


@router.get("/worlds/{world_id}/llm-settings")
def api_get_llm_settings(
    world_id: str,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    require_world_read_access(db, current_user, world_id)
    world = _world_or_404(db, world_id)
    provider_row = llm_policy.get_provider_row(db, world.id)
    return {
        "world_id": world.id,
        "settings": llm_policy.get_settings(world),
        "provider_config": llm_policy.serialize_provider_config(provider_row),
        "available_providers": list(llm_policy.PROVIDER_CATALOG.values()),
        "subscription_tiers": list_subscription_tiers(),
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

    settings = llm_policy.get_settings(world)
    if data.mode is not None:
        settings["mode"] = data.mode
    if data.clear_daily_budget:
        settings["daily_budget_usd"] = None
    elif data.daily_budget_usd is not None:
        settings["daily_budget_usd"] = data.daily_budget_usd
    if data.overrides is not None:
        settings["overrides"] = data.overrides
    saved = llm_policy.set_settings(world, settings)
    db.commit()
    return {"world_id": world.id, "settings": saved, "server_enabled": llm_policy.env_enabled()}


@router.put("/worlds/{world_id}/llm-provider")
def api_update_llm_provider(
    world_id: str,
    data: LLMProviderUpdate,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _world_or_404(db, world_id)
    require_world_write_access(db, current_user, world_id)
    require_host_if_shared(db, current_user, world_id, "change AI provider settings")

    access_mode = (data.access_mode or "server_default").strip().lower()
    if access_mode not in llm_policy.ACCESS_MODES:
        raise HTTPException(
            status_code=422,
            detail=f"access_mode must be one of {', '.join(llm_policy.ACCESS_MODES)}",
        )

    row = llm_policy.get_provider_row(db, world.id)
    if row is None:
        row = WorldLLMProviderDB(world_id=world.id)
        db.add(row)

    row.access_mode = access_mode

    if access_mode == "server_default":
        row.subscription_tier = None
        if data.clear_api_key:
            row.encrypted_api_key = None
            row.key_hint = None
    elif access_mode == "managed":
        tier_id = (data.subscription_tier or "").strip().lower()
        tier = resolve_tier(tier_id)
        if tier is None:
            raise HTTPException(
                status_code=422,
                detail="subscription_tier must be one of starter, pro, studio",
            )
        row.subscription_tier = tier["id"]
        if data.clear_api_key:
            row.encrypted_api_key = None
            row.key_hint = None
    elif access_mode == "byok":
        provider = (data.provider or row.provider or "").strip().lower()
        if provider not in llm_policy.BYOK_PROVIDERS:
            raise HTTPException(
                status_code=422,
                detail=f"provider must be one of {', '.join(llm_policy.BYOK_PROVIDERS)}",
            )
        row.subscription_tier = None
        row.provider = provider
        if data.model is not None:
            row.model = _clean_optional_str(data.model, 100)
        if data.api_base is not None:
            row.api_base = _clean_optional_str(data.api_base, 255)
        if data.clear_api_key:
            row.encrypted_api_key = None
            row.key_hint = None
        elif data.api_key is not None and data.api_key.strip():
            raw_key = data.api_key.strip()
            row.encrypted_api_key = encrypt_secret(raw_key)
            row.key_hint = mask_api_key(raw_key)

    db.commit()
    db.refresh(row)
    invalidate_world_llm(world.id)
    return {
        "world_id": world.id,
        "provider_config": llm_policy.serialize_provider_config(row),
    }


@router.post("/worlds/{world_id}/llm-test")
def api_test_llm_provider(
    world_id: str,
    data: Optional[LLMProviderTestRequest] = None,
    current_user: TokenData = Depends(get_current_user),
    db: Session = Depends(get_db_sync),
) -> Dict[str, Any]:
    world = _world_or_404(db, world_id)
    require_world_write_access(db, current_user, world_id)
    require_host_if_shared(db, current_user, world_id, "test AI provider connections")

    payload = data or LLMProviderTestRequest()
    row = llm_policy.get_provider_row(db, world.id)
    access_mode = (
        payload.access_mode or (row.access_mode if row else "server_default")
    ).strip().lower()
    if access_mode not in llm_policy.ACCESS_MODES:
        raise HTTPException(
            status_code=422,
            detail=f"access_mode must be one of {', '.join(llm_policy.ACCESS_MODES)}",
        )

    provider_name: Optional[str] = None
    model_name: Optional[str] = None
    api_key: Optional[str] = None
    api_base: Optional[str] = None

    if access_mode == "managed":
        tier_id = (payload.subscription_tier or (row.subscription_tier if row else "") or "").strip().lower()
        tier = resolve_tier(tier_id)
        if tier is None:
            raise HTTPException(status_code=422, detail="Unknown subscription tier")
        if not tier["available"]:
            return {
                "ok": False,
                "access_mode": "managed",
                "subscription_tier": tier["id"],
                "tier_label": tier["label"],
                "provider": None,
                "model": None,
                "latency_ms": 0,
                "detail": "This managed subscription tier is not enabled on the server.",
            }
        provider_name = tier["provider"]
        model_name = tier["model"]
    elif access_mode == "byok":
        provider_name = (payload.provider or (row.provider if row else "") or "").strip().lower()
        if provider_name not in llm_policy.BYOK_PROVIDERS:
            raise HTTPException(
                status_code=422,
                detail=f"provider must be one of {', '.join(llm_policy.BYOK_PROVIDERS)}",
            )
        model_name = _clean_optional_str(payload.model, 100) or (row.model if row else None)
        api_base = _clean_optional_str(payload.api_base, 255) or (row.api_base if row else None)
        if payload.api_key and payload.api_key.strip():
            api_key = payload.api_key.strip()
        elif row and row.encrypted_api_key:
            api_key = decrypt_secret(row.encrypted_api_key)
        if llm_policy.PROVIDER_CATALOG[provider_name]["requires_key"] and not api_key:
            return {
                "ok": False,
                "access_mode": "byok",
                "provider": provider_name,
                "model": model_name,
                "latency_ms": 0,
                "detail": "An API key is required for this provider.",
            }
    else:
        if not llm_policy.env_enabled():
            return {
                "ok": False,
                "access_mode": "server_default",
                "provider": None,
                "model": None,
                "latency_ms": 0,
                "detail": "Server-managed LLM is disabled (LLMFED_USE_LLM is off).",
            }
        provider_name = "auto"

    extra: Dict[str, Any] = {}
    if api_key:
        extra["api_key"] = api_key
    if api_base:
        extra["api_base"] = api_base

    try:
        client = LLMAbstraction(provider=provider_name or "auto", model=model_name, **extra)
        instance = client._create_provider(
            provider_name if provider_name and provider_name != "auto" else client.fallback_providers[0]
        ) if provider_name != "auto" else client.provider
        result = instance.test_connection()
    except Exception as exc:
        result = {
            "ok": False,
            "latency_ms": 0,
            "detail": redact_secrets(str(exc), (api_key,)),
        }

    detail = redact_secrets(result.get("detail") or "", (api_key,))[:250]
    ok = bool(result.get("ok"))
    latency_ms = int(result.get("latency_ms") or 0)

    if row is not None and not payload.api_key:
        row.last_test_ok = ok
        row.last_test_latency_ms = latency_ms
        row.last_test_error = None if ok else detail
        row.last_tested_at = datetime.now(timezone.utc)
        db.commit()

    return {
        "ok": ok,
        "access_mode": access_mode,
        "provider": None if access_mode == "managed" else provider_name,
        "model": None if access_mode == "managed" else model_name,
        "latency_ms": latency_ms,
        "detail": detail,
    }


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
