"""The fake LLM provider: offline, deterministic, and never picked by accident."""

import pytest

from llm_abstraction import provider as llm_provider
from llm_abstraction.provider import FakeProvider, LLMAbstraction, LLMMessage


def test_derived_replies_are_deterministic_and_recorded():
    fake = FakeProvider()
    first = fake.generate([LLMMessage("user", "cut a promo on Rex")])
    again = fake.generate([LLMMessage("user", "cut a promo on Rex")])
    other = fake.generate([LLMMessage("user", "cut a promo on Vee")])
    assert first.content == again.content
    assert first.content != other.content
    assert len(fake.calls) == 3
    assert fake.calls[0][0].content == "cut a promo on Rex"
    assert first.usage["total_tokens"] > 0
    assert first.cost_usd == 0.0


def test_queued_replies_come_first_then_derived():
    fake = FakeProvider(replies=["one"])
    fake.queue("two")
    out = [fake.generate([LLMMessage("user", "x")]).content for _ in range(3)]
    assert out[:2] == ["one", "two"]
    assert out[2].startswith("Fake reply ")


def test_cost_per_call_feeds_the_budget(monkeypatch):
    monkeypatch.delenv("LLMFED_BUDGET_HARD_USD", raising=False)
    llm = LLMAbstraction(provider="fake", fake_cost_usd=0.25)
    llm.generate("hello")
    llm.generate("again")
    assert llm.get_budget_summary()["lifetime_cost_usd"] == pytest.approx(0.5)


def test_fail_with_raises_the_given_error():
    fake = FakeProvider()
    fake.fail_with = RuntimeError("down")
    with pytest.raises(RuntimeError, match="down"):
        fake.generate([LLMMessage("user", "x")])


def test_auto_never_selects_fake():
    llm = LLMAbstraction(provider="auto", fallback_providers=["fake"])
    assert isinstance(llm.provider, FakeProvider)  # only when listed explicitly
    default = LLMAbstraction(provider="auto")
    assert "fake" not in default.fallback_providers


def test_get_llm_honours_provider_env(monkeypatch):
    monkeypatch.setenv("LLMFED_LLM_PROVIDER", "fake")
    monkeypatch.setattr(llm_provider, "_default_llm", None)
    llm = llm_provider.get_llm()
    assert isinstance(llm.provider, FakeProvider)
    monkeypatch.setattr(llm_provider, "_default_llm", None)


def test_fake_llm_fixture_routes_get_llm(fake_llm):
    fake_llm.queue("Scripted line for the test.")
    response = llm_provider.get_llm().generate("anything")
    assert response.content == "Scripted line for the test."
    assert len(fake_llm.calls) == 1
