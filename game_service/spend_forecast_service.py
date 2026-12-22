"""Spend forecast: about how much the next advance will spend on the LLM.

The next advance plays one game day. Its calls are estimated per feature as
``PER_SHOW`` calls for each show the world runs that day plus ``PER_DAY``
calls for the day itself, for the features the world's mode allows. Each
call is priced at what that feature has cost per call over the world's spend
history, or, with no history, at ``TYPICAL_PROMPT`` and ``TYPICAL_OUTPUT``
tokens on the configured model from the price table.

Replies already on the LLM tape for that day (a branch or a rewound world
replaying a day it played before) cost nothing, so taped calls are taken off.

A warning is given when the estimate would take today's spend past the
world's daily budget (after which the rest of the day uses templates).
It is an estimate: the real count depends on what happens on the day.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from typing import Dict, Optional

from sqlalchemy.orm import Session

from game_service import llm_policy, llm_tape, rng
from llm_abstraction import pricing
from models.game_models import ShowDB
from models.tape_models import LLMTapeDB

# Calls a show tends to make per feature, and calls a day makes whatever runs.
PER_SHOW: Dict[str, int] = {
    "promo": 2, "match_finish": 5, "match_narrative": 5, "commentary": 5, "fan_review": 1,
    "post_match": 2, "press": 1, "hype_package": 1, "promo_judge": 1,
}
PER_DAY: Dict[str, int] = {
    "storyline_booker": 1, "rival_promoter": 1, "business_exec": 1,
    "character_agency": 12, "social": 8, "memory": 6,
}
TYPICAL_PROMPT = 1500
TYPICAL_OUTPUT = 400


def _model() -> tuple:
    provider = (os.getenv("LLMFED_LLM_PROVIDER") or "anthropic").lower()
    if provider not in pricing.MODEL_SETTINGS:
        provider = "anthropic"
    return pricing.default_model(provider), provider in pricing.FREE_PROVIDERS


def _per_call_history(db: Session, world_id: str) -> Dict[str, float]:
    usage = llm_policy._load_usage(db, world_id)
    calls: Dict[str, int] = {}
    cost: Dict[str, float] = {}
    for day in usage.values():
        for feature, entry in (day.get("by_feature") or {}).items():
            calls[feature] = calls.get(feature, 0) + int(entry.get("calls", 0))
            cost[feature] = cost.get(feature, 0.0) + float(entry.get("cost_usd", 0.0))
    return {f: cost[f] / calls[f] for f in calls if calls[f] > 0}


def _taped(db: Session, world, tick: int) -> Dict[str, int]:
    seed = rng.world_seed(world)
    if seed is None:
        return {}
    out: Dict[str, int] = {}
    rows = db.query(LLMTapeDB.feature, LLMTapeDB.content).filter(
        LLMTapeDB.world_id.in_(llm_tape.chain(world)), LLMTapeDB.seed == seed, LLMTapeDB.tick == tick,
        ~LLMTapeDB.prompt_key.like(f"{llm_tape.ALLOW_PREFIX}%"))
    for feature, content in rows:
        if content is not None:
            out[feature] = out.get(feature, 0) + 1
    return out


def forecast(db: Session, world, today_spent: Optional[float] = None) -> Dict:
    settings = llm_policy.get_settings(world)
    report_base = {"world_id": world.id, "mode": settings["mode"], "budget_usd": settings["daily_budget_usd"]}
    if settings["mode"] == "off" or not llm_policy.env_enabled():
        return {**report_base, "estimate_usd": 0.0, "calls": 0, "by_feature": {}, "shows": 0, "taped_calls": 0,
                "warning": None, "reason": "off" if settings["mode"] == "off" else "disabled_on_server"}

    next_day = None
    if world.current_game_date:
        next_day = (date.fromisoformat(world.current_game_date[:10]) + timedelta(days=1)).isoformat()
    shows = db.query(ShowDB.id).filter(
        ShowDB.world_id == world.id, ShowDB.game_date == next_day, ShowDB.is_completed.isnot(True),
        ShowDB.is_canceled.isnot(True)).count() if next_day else 0
    history = _per_call_history(db, world.id)
    model, free = _model()
    typical = 0.0 if free else pricing.estimate_cost(model, TYPICAL_PROMPT, TYPICAL_OUTPUT)
    taped = _taped(db, world, (world.current_tick or 0) + 1)

    by_feature: Dict[str, Dict] = {}
    for feature in llm_policy.FEATURES:
        if not llm_policy.feature_enabled(settings, feature):
            continue
        calls = PER_SHOW.get(feature, 0) * shows + PER_DAY.get(feature, 0)
        free_calls = min(calls, taped.get(feature, 0))
        calls -= free_calls
        if calls <= 0:
            continue
        per_call = history.get(feature, typical)
        by_feature[feature] = {"calls": calls, "per_call_usd": round(per_call, 6),
                               "cost_usd": round(calls * per_call, 6),
                               "priced_from": "history" if feature in history else "price_table"}
    estimate = round(sum(v["cost_usd"] for v in by_feature.values()), 4)
    spent = today_spent if today_spent is not None else float(
        (llm_policy._load_usage(db, world.id).get(llm_policy._today()) or {}).get("cost_usd", 0.0))
    budget = settings["daily_budget_usd"]
    warning = None
    if budget is not None and spent + estimate > budget:
        warning = (f"The next advance may spend about ${estimate:.2f}. With ${spent:.2f} already spent today, "
                   f"that passes the ${budget:.2f} daily budget, and calls after that use templates.")
    return {**report_base, "estimate_usd": estimate, "calls": sum(v["calls"] for v in by_feature.values()),
            "by_feature": by_feature, "shows": shows, "taped_calls": sum(taped.values()), "model": model,
            "spent_today_usd": round(spent, 4), "warning": warning, "reason": None}
