"""Per-world LLM policy: whether a world may call the LLM, for what, and what it spent.

Two switches decide whether an LLM call happens:

* ``LLMFED_USE_LLM`` (env) is the server-wide ceiling. Unset means no world
  can call the LLM, whatever its own settings say.
* ``world_config["llm"]`` is the per-world setting::

      {
          "mode": "off" | "key_moments" | "full",   # default "off"
          "daily_budget_usd": float | None,          # default 1.0; None = no cap
          "overrides": {feature: bool, ...},         # optional
      }

  ``key_moments`` covers the few calls that matter most per show (promos,
  storyline booking, match finishes, narratives, commentary, fan reviews);
  ``full`` adds the high-volume ones (daily character agency, social posts,
  memory). ``overrides`` force a single feature on or off.

Inside :func:`world_scope` the world's setting applies, spend is counted per
feature, and a world that reached its daily budget falls back to templates
for the rest of that (UTC) day. Just before each call, the most it could cost
(its prompt plus every output token it may use) is checked against what is
left, so the last call of the day can't run past the cap. Spend is stored in ``WorldStateDB`` under the
``llm_usage`` key, one entry per UTC date. Outside any world scope (scripts)
only the env switch applies, as before.

The legacy agent engine (``/engine/advance``) has no world, so it runs inside
:func:`legacy_scope`: the env switch still applies, and its spend counts
against its own daily cap, ``LLMFED_LEGACY_DAILY_BUDGET_USD`` (default 1.0;
``none`` removes the cap). That ledger is kept in memory for the process.
"""

from __future__ import annotations

import contextvars
import logging
import os
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Iterator, Optional

from game_service import llm_tape
from sqlalchemy import select

logger = logging.getLogger(__name__)

MODES = ("off", "key_moments", "full")

KEY_MOMENT_FEATURES = frozenset({
    "promo",
    "world_builder",
    "storyline_booker",
    "match_finish",
    "match_narrative",
    "commentary",
    "fan_review",
    "backstage_talk",
    "away_digest",
    "promo_judge",
    "rival_promoter",
    "business_exec",
    "booker_assistant",
    "post_match",
    "booker_talk",
    "agent_voice",
    "press",
    "hype_package",
})
FULL_ONLY_FEATURES = frozenset({"character_agency", "social", "memory"})
FEATURES = tuple(sorted(KEY_MOMENT_FEATURES | FULL_ONLY_FEATURES))

USAGE_KEY = "llm_usage"
# Keep this many days of spend history per world.
USAGE_HISTORY_DAYS = 30


def env_enabled() -> bool:
    """The server-wide ceiling: is ``LLMFED_USE_LLM`` switched on?"""
    return os.getenv("LLMFED_USE_LLM", "").lower() in ("1", "true", "yes")


# Daily LLM spend cap (USD) for a world that has not set its own. A world can
# raise or lower it, or store None to remove the cap.
DEFAULT_DAILY_BUDGET_USD = 1.0


def default_settings() -> Dict[str, Any]:
    return {"mode": "off", "daily_budget_usd": DEFAULT_DAILY_BUDGET_USD, "overrides": {}}


def normalize_settings(raw: Any) -> Dict[str, Any]:
    """Return a clean settings dict, dropping anything unknown or invalid."""
    settings = default_settings()
    if not isinstance(raw, dict):
        return settings
    mode = raw.get("mode")
    if mode in MODES:
        settings["mode"] = mode
    if "daily_budget_usd" in raw:
        budget = raw["daily_budget_usd"]
        if budget is None:
            # An explicit None is the world owner removing the cap.
            settings["daily_budget_usd"] = None
        else:
            try:
                budget = float(budget)
            except (TypeError, ValueError):
                budget = -1.0
            if budget >= 0:
                settings["daily_budget_usd"] = budget
            # Anything invalid keeps the default cap.
    overrides = raw.get("overrides")
    if isinstance(overrides, dict):
        settings["overrides"] = {
            k: bool(v) for k, v in overrides.items() if k in FEATURES
        }
    return settings


def get_settings(world) -> Dict[str, Any]:
    """The world's LLM settings, with defaults filled in."""
    config = getattr(world, "world_config", None) or {}
    return normalize_settings(config.get("llm"))


def set_settings(world, settings: Dict[str, Any]) -> Dict[str, Any]:
    """Store normalized settings on the world (reassigns world_config)."""
    clean = normalize_settings(settings)
    config = dict(world.world_config or {})
    config["llm"] = clean
    world.world_config = config
    return clean


def feature_enabled(settings: Dict[str, Any], feature: str) -> bool:
    """Whether the world's mode and overrides allow this feature (ignores env and budget)."""
    override = settings.get("overrides", {}).get(feature)
    if override is not None:
        return bool(override) and settings.get("mode") != "off"
    mode = settings.get("mode", "off")
    if mode == "full":
        return True
    if mode == "key_moments":
        return feature in KEY_MOMENT_FEATURES
    return False


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _empty_day() -> Dict[str, Any]:
    return {"calls": 0, "cost_usd": 0.0, "by_feature": {}}


# ---------------------------------------------------------------------------
# World scope
# ---------------------------------------------------------------------------


@dataclass
class _Scope:
    world_id: str
    settings: Dict[str, Any]
    date: str
    spent_before: float
    pending: Dict[str, Any] = field(default_factory=_empty_day)
    feature: Optional[str] = None
    budget_hit: bool = False
    # Whether moves an outside AI promoter (a bot seat) makes may use this world's AI.
    bots_allowed: bool = False

    @property
    def spent_today(self) -> float:
        return self.spent_before + self.pending["cost_usd"]


_current: contextvars.ContextVar[Optional[_Scope]] = contextvars.ContextVar(
    "llmfed_llm_world_scope", default=None
)


_offline: contextvars.ContextVar[bool] = contextvars.ContextVar("llmfed_llm_offline", default=False)


@contextmanager
def offline() -> Iterator[None]:
    """Refuse every LLM call made inside the block, whatever the world allows.

    For dry runs such as a card draft, which must cost nothing and leave no trace.
    """
    token = _offline.set(True)
    try:
        yield
    finally:
        _offline.reset(token)


_bot_request: contextvars.ContextVar[bool] = contextvars.ContextVar("llmfed_llm_bot_request", default=False)


def mark_bot_request() -> None:
    """The request being served comes from a bot seat (an outside AI promoter).

    Its moves use the rules and templates, not the world's AI budget, unless
    the world's host has allowed bots to use it (see game_service.bot_seat_service).
    Set once per request, by authentication; each request has its own context.
    """
    _bot_request.set(True)


@contextmanager
def as_world() -> Iterator[None]:
    """Run the world's own work (a day advancing) at full AI, even inside a bot's request.

    A bot's ready mark can be the last one, so the whole world advances during its
    request; that advance is everyone's, not the bot's move.
    """
    token = _bot_request.set(False)
    try:
        yield
    finally:
        _bot_request.reset(token)


def current_world_id() -> Optional[str]:
    scope = _current.get()
    return scope.world_id if scope else None


def allowed(feature: str) -> bool:
    """May the code about to run call the LLM for ``feature``?

    Call this right before each LLM call. When it returns True inside a
    world scope, the next recorded call is attributed to ``feature``.
    """
    if not env_enabled() or _offline.get():
        return False
    scope = _current.get()
    if _bot_request.get() and (scope is None or not scope.bots_allowed):
        return False
    if scope is None:
        return True
    if not feature_enabled(scope.settings, feature):
        return False
    # Inside a seeded game day the budget's answer is taped, so a replay
    # takes the same turns as the day it replays (see game_service.llm_tape).
    if not llm_tape.allow(feature, within_budget):
        return False
    scope.feature = feature
    return True


def within_budget() -> bool:
    """Has the current world spent less than its daily budget? True outside a world scope."""
    scope = _current.get()
    if scope is None:
        return True
    budget = scope.settings.get("daily_budget_usd")
    if budget is not None and scope.spent_today >= budget:
        if not scope.budget_hit:
            scope.budget_hit = True
            logger.info(
                "World %s reached its daily LLM budget ($%.4f); using templates",
                scope.world_id, budget,
            )
        return False
    return True


def _record_usage(response) -> None:
    scope = _current.get()
    if scope is None:
        return
    cost = float(getattr(response, "cost_usd", 0.0) or 0.0)
    feature = scope.feature or "other"
    pending = scope.pending
    pending["calls"] += 1
    pending["cost_usd"] += cost
    entry = pending["by_feature"].setdefault(feature, {"calls": 0, "cost_usd": 0.0})
    entry["calls"] += 1
    entry["cost_usd"] += cost
    if not getattr(response, "price_known", True):
        # Charged at the price table's top rate; the panel says so.
        pending["unpriced_calls"] = pending.get("unpriced_calls", 0) + 1
        models = pending.setdefault("unpriced_models", [])
        model = str(getattr(response, "model", "") or "unknown")
        if model not in models:
            models.append(model)


def _guard_spend(worst_case_usd: float) -> None:
    """Refuse a call that could take the current world past its daily budget.

    ``within_budget`` only knows what was spent so far, so the last call of a
    day could start under the cap and finish over it. This runs just before
    the call is sent, with the most it could cost, and raises
    ``BudgetExceededError`` (the caller then uses its template) when that
    could pass the cap. A refused call costs nothing.
    """
    scope = _current.get()
    if scope is None:
        return
    budget = scope.settings.get("daily_budget_usd")
    if budget is None:
        return
    if scope.spent_today + max(0.0, float(worst_case_usd or 0.0)) > budget:
        from llm_abstraction.provider import BudgetExceededError

        if not scope.budget_hit:
            scope.budget_hit = True
            logger.info(
                "World %s stopped short of its daily LLM budget ($%.4f of $%.4f spent; "
                "the next call could cost up to $%.4f); using templates",
                scope.world_id, scope.spent_today, budget, worst_case_usd,
            )
        pending = scope.pending
        pending["refused_calls"] = pending.get("refused_calls", 0) + 1
        raise BudgetExceededError(
            f"World {scope.world_id}: a call costing up to ${worst_case_usd:.4f} "
            f"would pass the daily budget (${scope.spent_today:.4f} of ${budget:.4f} spent)"
        )


def _register_listener() -> None:
    try:
        from llm_abstraction.provider import add_spend_guard, add_usage_listener
    except ImportError:  # pragma: no cover - llm_abstraction ships with the repo
        return
    add_usage_listener(_record_usage)
    add_spend_guard(_guard_spend)


_register_listener()


async def _load_usage(db, world_id: str) -> Dict[str, Any]:
    from models.core_models import WorldStateDB

    row = (await db.scalars(select(WorldStateDB).where(WorldStateDB.world_id == world_id, WorldStateDB.key == USAGE_KEY))).first()
    return dict(row.value) if row and isinstance(row.value, dict) else {}


async def _flush(db, scope: _Scope) -> None:
    if scope.pending["calls"] == 0 and not scope.pending.get("refused_calls"):
        return
    from models.core_models import WorldStateDB

    row = (await db.scalars(select(WorldStateDB).where(WorldStateDB.world_id == scope.world_id, WorldStateDB.key == USAGE_KEY))).first()
    usage = dict(row.value) if row and isinstance(row.value, dict) else {}
    day = usage.get(scope.date) or _empty_day()
    prev_day = day
    day = {
        "calls": int(day.get("calls", 0)) + scope.pending["calls"],
        "cost_usd": round(float(day.get("cost_usd", 0.0)) + scope.pending["cost_usd"], 6),
        "by_feature": dict(day.get("by_feature") or {}),
    }
    for key in ("unpriced_calls", "unpriced_models", "refused_calls"):
        if key in prev_day:
            day[key] = prev_day[key]
    for feature, entry in scope.pending["by_feature"].items():
        prev = day["by_feature"].get(feature) or {"calls": 0, "cost_usd": 0.0}
        day["by_feature"][feature] = {
            "calls": int(prev.get("calls", 0)) + entry["calls"],
            "cost_usd": round(float(prev.get("cost_usd", 0.0)) + entry["cost_usd"], 6),
        }
    if scope.pending.get("unpriced_calls"):
        day["unpriced_calls"] = int(day.get("unpriced_calls", 0)) + scope.pending["unpriced_calls"]
        models = list(day.get("unpriced_models") or [])
        for model in scope.pending.get("unpriced_models", []):
            if model not in models:
                models.append(model)
        day["unpriced_models"] = models
    if scope.pending.get("refused_calls"):
        # Calls refused because they could have passed the cap: the day is
        # on templates even though a little budget is left.
        day["refused_calls"] = int(day.get("refused_calls", 0)) + scope.pending["refused_calls"]
    usage[scope.date] = day
    for old in sorted(usage)[:-USAGE_HISTORY_DAYS]:
        usage.pop(old, None)
    if row is None:
        db.add(WorldStateDB(world_id=scope.world_id, key=USAGE_KEY, value=usage))
    else:
        row.value = usage
    await db.flush()
    scope.spent_before += scope.pending["cost_usd"]
    scope.pending = _empty_day()


@asynccontextmanager
async def world_scope(db, world) -> Iterator[None]:
    """Apply ``world``'s LLM settings to everything run inside the block.

    Spend recorded inside the block is written to the world's ledger on the
    session when the block exits; the caller commits as usual. Nesting a
    scope for the same world reuses the outer one.
    """
    outer = _current.get()
    if outer is not None and outer.world_id == world.id:
        yield
        return
    date = _today()
    usage = await _load_usage(db, world.id)
    spent = float((usage.get(date) or {}).get("cost_usd", 0.0))
    scope = _Scope(world_id=world.id, settings=get_settings(world), date=date, spent_before=spent,
                   bots_allowed=bool((getattr(world, "world_config", None) or {}).get("bots_use_world_ai")))
    token = _current.set(scope)
    try:
        yield
    finally:
        _current.reset(token)
        try:
            await _flush(db, scope)
        except Exception as exc:  # never let bookkeeping break a tick
            logger.warning("Could not record LLM spend for world %s: %s", world.id, exc)


# ---------------------------------------------------------------------------
# Legacy agent engine
# ---------------------------------------------------------------------------

LEGACY_SCOPE_ID = "legacy-engine"
LEGACY_FEATURE = "legacy_agent"
LEGACY_BUDGET_ENV = "LLMFED_LEGACY_DAILY_BUDGET_USD"

# Spend per UTC date for the legacy engine, for this process only.
_legacy_usage: Dict[str, Dict[str, Any]] = {}


def legacy_daily_budget() -> Optional[float]:
    """The legacy engine's daily cap in USD, or None for no cap."""
    raw = os.getenv(LEGACY_BUDGET_ENV, "").strip().lower()
    if raw in ("none", "off", "unlimited"):
        return None
    if not raw:
        return DEFAULT_DAILY_BUDGET_USD
    try:
        value = float(raw)
    except ValueError:
        logger.warning("Ignoring %s=%r; using $%.2f", LEGACY_BUDGET_ENV, raw, DEFAULT_DAILY_BUDGET_USD)
        return DEFAULT_DAILY_BUDGET_USD
    return value if value >= 0 else DEFAULT_DAILY_BUDGET_USD


def legacy_usage_today() -> Dict[str, Any]:
    return dict(_legacy_usage.get(_today()) or _empty_day())


@contextmanager
def legacy_scope() -> Iterator[None]:
    """Run the legacy agent engine's LLM calls against its own daily budget."""
    date = _today()
    spent = float((_legacy_usage.get(date) or {}).get("cost_usd", 0.0))
    settings = {
        "mode": "full",
        "daily_budget_usd": legacy_daily_budget(),
        "overrides": {LEGACY_FEATURE: True},
    }
    scope = _Scope(world_id=LEGACY_SCOPE_ID, settings=settings, date=date, spent_before=spent)
    token = _current.set(scope)
    try:
        yield
    finally:
        _current.reset(token)
        day = _legacy_usage.setdefault(date, _empty_day())
        day["calls"] += scope.pending["calls"]
        day["cost_usd"] = round(day["cost_usd"] + scope.pending["cost_usd"], 6)
        if scope.pending.get("refused_calls"):
            day["refused_calls"] = int(day.get("refused_calls", 0)) + scope.pending["refused_calls"]
        for old in sorted(_legacy_usage)[:-USAGE_HISTORY_DAYS]:
            _legacy_usage.pop(old, None)


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def _prices_checked() -> Optional[str]:
    try:
        from llm_abstraction.pricing import PRICES_CHECKED
    except ImportError:  # pragma: no cover
        return None
    return PRICES_CHECKED


def provider_status() -> Dict[str, Any]:
    """Whether an LLM provider can be reached right now, without spending."""
    if not env_enabled():
        return {"available": False, "reason": "disabled_on_server"}
    try:
        from llm_abstraction.provider import get_llm

        provider = get_llm().provider
        return {"available": True, "provider": type(provider).__name__}
    except Exception as exc:
        return {"available": False, "reason": "no_provider", "detail": str(exc)}


async def usage_report(db, world, days: int = 7) -> Dict[str, Any]:
    """Settings, today's spend and recent history for one world."""
    settings = get_settings(world)
    usage = await _load_usage(db, world.id)
    today = _today()
    today_entry = usage.get(today) or _empty_day()
    budget = settings["daily_budget_usd"]
    spent = float(today_entry.get("cost_usd", 0.0))
    # A call that could have passed the cap was refused: what's left is too
    # little for another call, so the day is on templates.
    stopped_short = int(today_entry.get("refused_calls", 0)) > 0
    reached = budget is not None and (spent >= budget or stopped_short)
    status = provider_status()
    active = settings["mode"] != "off" and status["available"]
    return {
        "world_id": world.id,
        "settings": settings,
        "server_enabled": env_enabled(),
        "provider": status,
        # True when the world wants the LLM but will get templates instead.
        "using_templates": not active or reached,
        "today": {
            "date": today,
            "calls": int(today_entry.get("calls", 0)),
            "cost_usd": round(spent, 6),
            "budget_usd": budget,
            "remaining_usd": None if budget is None else round(max(0.0, budget - spent), 6),
            "budget_reached": reached,
            "refused_calls": int(today_entry.get("refused_calls", 0)),
            "by_feature": today_entry.get("by_feature", {}),
            # Calls to a model the price table doesn't know, charged at the
            # table's highest rate so the budget still binds.
            "unpriced_calls": int(today_entry.get("unpriced_calls", 0)),
            "unpriced_models": list(today_entry.get("unpriced_models") or []),
        },
        "prices_checked": _prices_checked(),
        "history": [
            {"date": d, **usage[d]} for d in sorted(usage, reverse=True)[:max(1, days)]
        ],
    }
