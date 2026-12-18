"""Managed subscription tiers with prescriptive model labels.

As an alternative to BYOK, a server operator can offer managed AI tiers where
the platform supplies the underlying provider, model, and API keys behind
player-friendly prescriptive labels (e.g. Starter, Pro, Studio).

Operators can override each tier's backing provider and model via environment
variables:
- ``LLMFED_TIER_STARTER_PROVIDER`` / ``LLMFED_TIER_STARTER_MODEL``
- ``LLMFED_TIER_PRO_PROVIDER`` / ``LLMFED_TIER_PRO_MODEL``
- ``LLMFED_TIER_STUDIO_PROVIDER`` / ``LLMFED_TIER_STUDIO_MODEL``
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class SubscriptionTier:
    id: str
    label: str
    tagline: str
    description: str
    default_provider: str
    default_model: str
    recommended_daily_budget_usd: float
    badge: str


MANAGED_TIERS: Dict[str, SubscriptionTier] = {
    "starter": SubscriptionTier(
        id="starter",
        label="Starter — Fast Storyteller",
        tagline="Quick promos, match calls, and daily locker-room reactions",
        description=(
            "Platform-hosted fast model tuned for snappy commentary, backstage "
            "talks, and high-volume daily world simulation."
        ),
        default_provider="anthropic",
        default_model="claude-haiku-4-5",
        recommended_daily_budget_usd=1.00,
        badge="Fast",
    ),
    "pro": SubscriptionTier(
        id="pro",
        label="Pro — Creative Director",
        tagline="Richer character voices, deeper feuds, and nuanced booking",
        description=(
            "Platform-hosted balanced flagship model for sharper promos, "
            "layered rivalries, and authentic broadcast booth banter."
        ),
        default_provider="anthropic",
        default_model="claude-sonnet-4-6",
        recommended_daily_budget_usd=2.50,
        badge="Recommended",
    ),
    "studio": SubscriptionTier(
        id="studio",
        label="Studio — Flagship Showrunner",
        tagline="Maximum storytelling depth for marquee PPVs and long-term arcs",
        description=(
            "Platform-hosted top-tier reasoning and creative writing model for "
            "main-event promos, year-long arcs, and prestige leagues."
        ),
        default_provider="anthropic",
        default_model="claude-opus-4-6",
        recommended_daily_budget_usd=5.00,
        badge="Flagship",
    ),
}

TIER_ORDER = ("starter", "pro", "studio")


def _provider_has_server_key(provider_name: str) -> bool:
    """Whether the server environment has credentials for ``provider_name``."""
    p = (provider_name or "").strip().lower()
    if p == "fake":
        return True
    if p == "ollama":
        return True
    if p == "openai":
        return bool(os.getenv("OPENAI_API_KEY"))
    if p == "anthropic":
        return bool(os.getenv("ANTHROPIC_API_KEY"))
    if p == "gemini":
        return bool(os.getenv("GOOGLE_API_KEY"))
    return False


def managed_subscriptions_enabled() -> bool:
    """Whether platform-managed subscription tiers are enabled on this server."""
    explicit = os.getenv("LLMFED_MANAGED_SUBSCRIPTIONS_ENABLED", "").strip().lower()
    if explicit in ("0", "false", "no", "off"):
        return False
    if explicit in ("1", "true", "yes", "on"):
        return True
    return os.getenv("LLMFED_USE_LLM", "").strip().lower() in ("1", "true", "yes")


def resolve_tier(tier_id: str) -> Optional[Dict[str, Any]]:
    """Resolve a prescriptive tier id to its server-configured provider & model."""
    tier = MANAGED_TIERS.get((tier_id or "").strip().lower())
    if tier is None:
        return None
    env_prefix = f"LLMFED_TIER_{tier.id.upper()}"
    default_server_provider = (os.getenv("LLMFED_LLM_PROVIDER") or "").strip().lower()
    provider = (
        os.getenv(f"{env_prefix}_PROVIDER")
        or (default_server_provider if default_server_provider not in ("", "auto") else "")
        or tier.default_provider
    ).strip().lower()
    model = (os.getenv(f"{env_prefix}_MODEL") or tier.default_model).strip()
    return {
        "id": tier.id,
        "label": tier.label,
        "tagline": tier.tagline,
        "description": tier.description,
        "badge": tier.badge,
        "provider": provider,
        "model": model,
        "recommended_daily_budget_usd": tier.recommended_daily_budget_usd,
        "available": managed_subscriptions_enabled() and _provider_has_server_key(provider),
    }


def list_subscription_tiers() -> List[Dict[str, Any]]:
    """Public metadata for all managed subscription tiers (never exposes keys)."""
    result = []
    for tier_id in TIER_ORDER:
        resolved = resolve_tier(tier_id)
        if resolved is None:
            continue
        result.append({
            "id": resolved["id"],
            "label": resolved["label"],
            "tagline": resolved["tagline"],
            "description": resolved["description"],
            "badge": resolved["badge"],
            "recommended_daily_budget_usd": resolved["recommended_daily_budget_usd"],
            "available": resolved["available"],
        })
    return result
