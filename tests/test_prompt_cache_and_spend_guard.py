"""Prompt caching on Claude and the hard stop at a world's daily LLM budget."""

import random
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from game_service import llm_policy
from game_service.world_service import create_world
from game_service.world_ticker import WorldTicker
from llm_abstraction import provider as llm_provider
from llm_abstraction.pricing import PRICES, estimate_cost, price_for, worst_case_cost
from llm_abstraction.provider import (
    CACHE_MIN_SYSTEM_CHARS,
    AnthropicProvider,
    BudgetExceededError,
    LLMMessage,
    TokenBudget,
)
from models.game_models import Base


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with sessionmaker(bind=engine)() as session:
        yield session
    engine.dispose()


@pytest.fixture
def world(db):
    random.seed(7)
    created = create_world(db, "Guard World")
    db.commit()
    return created


# -- prices with caching --------------------------------------------------------

def test_cache_write_and_read_rates():
    haiku = PRICES["claude-haiku-5-5"]
    assert haiku.cache_write_rate == pytest.approx(0.125)
    assert haiku.cache_read_rate == pytest.approx(0.01)
    # Where Anthropic publishes its own read price, the table uses it.
    assert PRICES["claude-opus-5-5"].cache_read_rate == pytest.approx(0.20)
    assert PRICES["claude-sonnet-5-5"].cache_read_rate == pytest.approx(0.10)


def test_cost_counts_cached_tokens_at_their_own_rates():
    plain = estimate_cost("claude-opus-5-5", 10_000, 500)
    cached = estimate_cost("claude-opus-5-5", 200, 500, cache_read_tokens=9_800)
    assert plain == pytest.approx((10_000 * 4 + 500 * 20) / 1e6)
    assert cached == pytest.approx((200 * 4 + 500 * 20 + 9_800 * 0.20) / 1e6)
    assert cached < plain
    first = estimate_cost("claude-opus-5-5", 200, 500, cache_write_tokens=9_800)
    assert first == pytest.approx((200 * 4 + 500 * 20 + 9_800 * 5.0) / 1e6)


def test_worst_case_is_never_below_a_real_call():
    price, _ = price_for("claude-haiku-5-5")
    worst = worst_case_cost("claude-haiku-5-5", 3_000, 1_024)
    for real in (price.cost(3_000, 1_024), price.cost(100, 1_024, cache_read_tokens=2_900),
                 price.cost(100, 1_024, cache_write_tokens=2_900)):
        assert real <= worst + 1e-12


# -- the Claude request ---------------------------------------------------------

def _fake_claude(usage):
    client = MagicMock()
    response = SimpleNamespace(
        content=[SimpleNamespace(text="Brawl it out.")],
        model="claude-opus-5-5",
        usage=usage,
        stop_reason="end_turn",
    )
    client.messages.create.return_value = response
    return client


def _usage(input_tokens=0, output_tokens=0, write=0, read=0):
    return SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens,
                           cache_creation_input_tokens=write, cache_read_input_tokens=read)


def _send(system, usage=None, **provider_kwargs):
    client = _fake_claude(usage or _usage(50, 20))
    with patch("anthropic.Anthropic", return_value=client):
        provider = AnthropicProvider("claude-opus-5-5", api_key="x", **provider_kwargs)
        response = provider.generate([LLMMessage(role="system", content=system),
                                      LLMMessage(role="user", content="Book the main event.")])
    return client.messages.create.call_args.kwargs, response


def test_long_system_prompt_is_marked_for_caching(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_PROMPT_CACHE", raising=False)
    kwargs, _ = _send("x" * CACHE_MIN_SYSTEM_CHARS)
    assert kwargs["system"] == [{"type": "text", "text": "x" * CACHE_MIN_SYSTEM_CHARS,
                                 "cache_control": {"type": "ephemeral"}}]


def test_short_system_prompt_stays_plain(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_PROMPT_CACHE", raising=False)
    kwargs, _ = _send("You book wrestling shows.")
    assert kwargs["system"] == "You book wrestling shows."


def test_caching_can_be_switched_off(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_PROMPT_CACHE", "off")
    kwargs, _ = _send("x" * 5_000)
    assert kwargs["system"] == "x" * 5_000
    monkeypatch.delenv("ANTHROPIC_PROMPT_CACHE")
    kwargs, _ = _send("x" * 5_000, prompt_cache="off")
    assert kwargs["system"] == "x" * 5_000


def test_cached_reply_is_billed_at_the_cache_rates(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_PROMPT_CACHE", raising=False)
    _, response = _send("x" * 5_000, usage=_usage(input_tokens=30, output_tokens=40, read=1_400))
    assert response.usage["prompt_tokens"] == 1_430
    assert response.usage["cache_read_tokens"] == 1_400
    assert response.usage["cache_write_tokens"] == 0
    assert response.usage["total_tokens"] == 1_470
    assert response.cost_usd == pytest.approx((30 * 4 + 40 * 20 + 1_400 * 0.20) / 1e6)


def test_missing_cache_counts_read_as_zero(monkeypatch):
    usage = SimpleNamespace(input_tokens=15, output_tokens=25)
    _, response = _send("hi", usage=usage)
    assert response.usage["prompt_tokens"] == 15
    assert response.cost_usd == pytest.approx(estimate_cost("claude-opus-5-5", 15, 25))


def test_claude_worst_case_covers_the_prompt_and_output():
    provider = AnthropicProvider("claude-opus-5-5", api_key="x")
    messages = [LLMMessage(role="user", content="y" * 3_000)]
    worst = provider.worst_case_cost(messages, 1_024)
    assert worst >= estimate_cost("claude-opus-5-5", 1_000, 1_024)


# -- the server's lifetime hard limit ------------------------------------------

def test_hard_limit_refuses_a_call_that_could_pass_it(monkeypatch):
    monkeypatch.setenv("LLMFED_BUDGET_HARD_USD", "1.00")
    budget = TokenBudget()
    budget.lifetime_cost_usd = 0.95
    budget.check_budget()  # nothing pending: under the limit
    budget.check_budget(next_call_usd=0.04)
    with pytest.raises(BudgetExceededError):
        budget.check_budget(next_call_usd=0.06)


# -- the per-world daily cap ----------------------------------------------------

def _llm_on(monkeypatch, fake_llm, cost):
    monkeypatch.setenv("LLMFED_USE_LLM", "1")
    fake_llm.cost_per_call = cost


def test_call_that_could_pass_the_cap_is_never_sent(db, world, monkeypatch, fake_llm):
    _llm_on(monkeypatch, fake_llm, 0.04)
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 0.10})
    db.commit()
    llm = llm_provider.get_llm()
    with llm_policy.world_scope(db, world):
        llm.generate("one")
        llm.generate("two")
        with pytest.raises(BudgetExceededError):
            llm.generate("three")  # $0.08 spent, $0.04 more would pass $0.10
    db.commit()
    assert len(fake_llm.calls) == 2
    today = llm_policy.usage_report(db, world)["today"]
    assert today["cost_usd"] == pytest.approx(0.08)
    assert today["refused_calls"] == 1
    assert today["budget_reached"] is True
    assert llm_policy.usage_report(db, world)["using_templates"] is True


def test_call_that_fits_goes_ahead(db, world, monkeypatch, fake_llm):
    _llm_on(monkeypatch, fake_llm, 0.05)
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 0.10})
    db.commit()
    llm = llm_provider.get_llm()
    with llm_policy.world_scope(db, world):
        llm.generate("one")
        llm.generate("two")  # lands exactly on the cap
    db.commit()
    assert len(fake_llm.calls) == 2
    today = llm_policy.usage_report(db, world)["today"]
    assert today["cost_usd"] == pytest.approx(0.10)
    assert today["refused_calls"] == 0


def test_no_cap_means_no_guard(db, world, monkeypatch, fake_llm):
    _llm_on(monkeypatch, fake_llm, 5.0)
    monkeypatch.setenv(llm_policy.WORLD_MAX_ENV, "none")
    monkeypatch.setenv(llm_policy.SERVER_BUDGET_ENV, "none")
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": None})
    db.commit()
    with llm_policy.world_scope(db, world):
        llm_provider.get_llm().generate("big")
    assert len(fake_llm.calls) == 1


def _generate(times=1):
    for _ in range(times):
        llm_provider.get_llm().generate("words")


def test_the_whole_server_stops_at_its_own_budget(db, world, monkeypatch, fake_llm):
    _llm_on(monkeypatch, fake_llm, 0.4)
    monkeypatch.setenv(llm_policy.SERVER_BUDGET_ENV, "1.0")
    other = create_world(db, "Next door")
    for w in (world, other):
        llm_policy.set_settings(w, {"mode": "full", "daily_budget_usd": 1.0, "big_nights": "none"})
    db.commit()
    with llm_policy.world_scope(db, world):
        _generate()
    _generate()  # outside any world counts too
    with llm_policy.world_scope(db, other):
        assert llm_policy.allowed("promo")  # $0.20 left, so it may ask
        with pytest.raises(BudgetExceededError, match="server's daily budget"):
            _generate()
    with pytest.raises(BudgetExceededError):
        _generate()
    assert len(fake_llm.calls) == 2 and llm_policy.server_spent_today() == pytest.approx(0.8)

    monkeypatch.setenv(llm_policy.SERVER_BUDGET_ENV, "0.8")
    assert not llm_policy.allowed("promo")
    with llm_policy.world_scope(db, other):
        assert not llm_policy.allowed("promo")
    report = llm_policy.usage_report(db, other)
    assert report["server_budget_reached"] and report["using_templates"] and not report["today"]["budget_reached"]


def test_a_restart_picks_the_days_spending_up_from_the_worlds(db, world, monkeypatch, fake_llm):
    _llm_on(monkeypatch, fake_llm, 0.4)
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 1.0, "big_nights": "none"})
    with llm_policy.world_scope(db, world):
        _generate(2)
    db.commit()
    llm_policy.reset_server_day()
    assert llm_policy.server_spent_today() == 0
    with llm_policy.world_scope(db, create_world(db, "Next door")):
        assert llm_policy.server_spent_today() == pytest.approx(0.8)


@pytest.mark.parametrize(("raw", "budget"), [("", 5.0), ("2", 2.0), ("0", 0.0), ("none", None), ("-1", 5.0), ("nan", 5.0), ("x", 5.0)])
def test_reading_the_servers_budget(monkeypatch, raw, budget):
    monkeypatch.setenv(llm_policy.SERVER_BUDGET_ENV, raw)
    assert llm_policy.server_daily_budget() == budget


def test_game_never_passes_the_cap_and_falls_back(db, world, monkeypatch, fake_llm):
    _llm_on(monkeypatch, fake_llm, 0.01)
    llm_policy.set_settings(world, {"mode": "full", "daily_budget_usd": 0.035})
    db.commit()
    WorldTicker(db, world.id).tick(7)
    db.commit()
    today = llm_policy.usage_report(db, world)["today"]
    assert len(fake_llm.calls) == 3
    assert today["cost_usd"] <= 0.035
    assert today["budget_reached"] is True
    assert today["refused_calls"] >= 1


def test_a_provider_that_cannot_price_itself_is_priced_by_its_model():
    from llm_abstraction.provider import LLMAbstraction, LLMMessage

    class Plain:
        model = "claude-haiku-5-5"

    client = LLMAbstraction.__new__(LLMAbstraction)
    client.provider, client.model = Plain(), "claude-haiku-5-5"
    worst = client._worst_case([LLMMessage(role="user", content="hello there")], 1000)
    assert worst > 0
