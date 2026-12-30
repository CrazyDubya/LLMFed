"""Spend forecast for the next advance."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import llm_policy, spend_forecast_service as sf
from llm_abstraction import pricing
from models.game_models import Base, GameFederationDB, ShowDB, WorldDB, WorldStateDB
from models.tape_models import LLMTapeDB


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    monkeypatch.delenv("LLMFED_LLM_PROVIDER", raising=False)
    monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    s = sessionmaker(bind=engine)()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _world(db, mode="key_moments", budget=1.0, seed=None, shows=1):
    config = {"llm": {"mode": mode, "daily_budget_usd": budget}}
    if seed is not None:
        config["seed"] = seed
    world = WorldDB(id="w", name="W", current_game_date="2026-03-01", current_tick=10, world_config=config)
    db.add(world)
    db.add(GameFederationDB(id="f", world_id="w", name="F"))
    for i in range(shows):
        db.add(ShowDB(id=f"s{i}", world_id="w", federation_id="f", name=f"S{i}", game_date="2026-03-02"))
    db.add(ShowDB(id="later", world_id="w", federation_id="f", name="Later", game_date="2026-03-09"))
    db.flush()
    return world


def test_counts_calls_from_the_days_shows_and_prices_them_from_the_table(db):
    world = _world(db, shows=2)
    out = sf.forecast(db, world, today_spent=0.0)
    typical = pricing.estimate_cost(pricing.default_model("anthropic"), sf.TYPICAL_PROMPT, sf.TYPICAL_OUTPUT)
    assert out["shows"] == 2
    assert out["by_feature"]["match_finish"] == {"calls": 10, "per_call_usd": round(typical, 6),
                                                 "cost_usd": round(10 * typical, 6), "priced_from": "price_table"}
    assert "character_agency" not in out["by_feature"]          # key moments leaves out the full-only features
    assert out["estimate_usd"] == round(sum(v["cost_usd"] for v in out["by_feature"].values()), 4)


def test_history_sets_the_per_call_price(db):
    world = _world(db)
    db.add(WorldStateDB(world_id="w", key=llm_policy.USAGE_KEY, value={
        "2026-12-18": {"calls": 4, "cost_usd": 0.04, "by_feature": {"promo": {"calls": 4, "cost_usd": 0.04}}}}))
    db.flush()
    promo = sf.forecast(db, world, today_spent=0.0)["by_feature"]["promo"]
    assert promo["per_call_usd"] == 0.01 and promo["priced_from"] == "history" and promo["calls"] == 2


def test_estimate_against_the_tape(db):
    world = _world(db, seed=42)
    before = sf.forecast(db, world, today_spent=0.0)
    for n in range(3):
        db.add(LLMTapeDB(world_id="w", seed=42, tick=11, feature="commentary", prompt_key=f"k{n}", occurrence=0,
                         content="taped line"))
    db.add(LLMTapeDB(world_id="w", seed=42, tick=11, feature="commentary", prompt_key="allow:commentary",
                     occurrence=0, content="yes"))
    db.add(LLMTapeDB(world_id="w", seed=42, tick=12, feature="commentary", prompt_key="k9", occurrence=0,
                     content="another day"))
    db.flush()
    after = sf.forecast(db, world, today_spent=0.0)
    assert after["taped_calls"] == 3
    assert after["by_feature"]["commentary"]["calls"] == before["by_feature"]["commentary"]["calls"] - 3
    assert after["estimate_usd"] < before["estimate_usd"]


def test_warns_when_the_advance_would_pass_the_daily_budget(db):
    world = _world(db, budget=1.0)
    out = sf.forecast(db, world, today_spent=0.999)
    assert out["warning"].startswith("The next advance may spend about $")
    assert "$1.00 daily budget" in out["warning"]
    assert sf.forecast(db, world, today_spent=0.0)["warning"] is None
    assert sf.forecast(db, world, today_spent=50.0)["warning"]


def test_off_or_disabled_costs_nothing(db, monkeypatch):
    world = _world(db, mode="off")
    assert sf.forecast(db, world)["estimate_usd"] == 0.0 and sf.forecast(db, world)["reason"] == "off"
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 1.0})
    monkeypatch.setenv("LLMFED_USE_LLM", "")
    assert sf.forecast(db, world)["reason"] == "disabled_on_server"
