"""The legacy agent engine (/engine/advance) obeys the server LLM switch and its own daily budget."""
from types import SimpleNamespace

import pytest

from core_engine import engine as engine_mod
from core_engine.engine import create_engine
from game_service import llm_policy


@pytest.fixture(autouse=True)
def _fresh_ledger(monkeypatch):
    monkeypatch.setattr(llm_policy, "_legacy_usage", {})
    monkeypatch.delenv(llm_policy.LEGACY_BUDGET_ENV, raising=False)


@pytest.fixture
def engine(monkeypatch, fake_llm):
    async def one_participant(db):
        return [SimpleNamespace(agent_id="legacy-1", role="participant", gimmick_description="")]

    monkeypatch.setattr(engine_mod, "get_agents", one_participant)
    eng = create_engine()
    assert eng.llm_client.provider is fake_llm
    return eng


@pytest.mark.asyncio
async def test_server_switch_off_means_no_llm_calls(engine, fake_llm, monkeypatch):
    monkeypatch.delenv("LLMFED_USE_LLM", raising=False)
    results = await engine.run_ticks(3)
    assert len(results) == 3
    assert fake_llm.calls == []
    assert llm_policy.legacy_usage_today()["calls"] == 0


@pytest.mark.asyncio
async def test_spend_is_counted_and_stops_at_the_daily_budget(engine, fake_llm, monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    monkeypatch.setenv(llm_policy.LEGACY_BUDGET_ENV, "0.25")
    fake_llm.cost_per_call = 0.1

    results = await engine.run_ticks(6)

    assert len(results) == 6
    # After two calls ($0.20), a third ($0.10 more) could pass $0.25, so it is
    # never sent: the cap holds and the remaining ticks use stub actions.
    assert len(fake_llm.calls) == 2
    today = llm_policy.legacy_usage_today()
    assert today["calls"] == 2
    assert today["cost_usd"] == pytest.approx(0.2)
    assert today["cost_usd"] <= 0.25

    await engine.run_ticks(2)
    assert len(fake_llm.calls) == 2, "a later call the same day stays on stub actions"


@pytest.mark.asyncio
async def test_no_cap_when_budget_is_none(engine, fake_llm, monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    monkeypatch.setenv(llm_policy.LEGACY_BUDGET_ENV, "none")
    monkeypatch.setenv(llm_policy.SERVER_BUDGET_ENV, "none")
    fake_llm.cost_per_call = 5.0
    await engine.run_ticks(3)
    assert len(fake_llm.calls) == 3


def test_default_budget_matches_worlds(monkeypatch):
    assert llm_policy.legacy_daily_budget() == llm_policy.DEFAULT_DAILY_BUDGET_USD
    monkeypatch.setenv(llm_policy.LEGACY_BUDGET_ENV, "not-a-number")
    assert llm_policy.legacy_daily_budget() == llm_policy.DEFAULT_DAILY_BUDGET_USD
    monkeypatch.setenv(llm_policy.LEGACY_BUDGET_ENV, "2.5")
    assert llm_policy.legacy_daily_budget() == 2.5


@pytest.mark.asyncio
async def test_legacy_spend_never_lands_on_a_world(engine, fake_llm, monkeypatch):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = 0.01
    await engine.run_ticks(1)
    assert llm_policy.current_world_id() is None
