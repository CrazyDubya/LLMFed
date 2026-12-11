"""The LLM price table: every model the game can be pointed at has a price.

If a test here fails after a provider default or a sample config changed,
add the model's current price to llm_abstraction/pricing.py (and bump
PRICES_CHECKED) rather than loosening the test.
"""

import re
from pathlib import Path

import pytest

from llm_abstraction import pricing
from llm_abstraction.pricing import (
    FREE_PROVIDERS,
    MODEL_SETTINGS,
    PRICES,
    UNKNOWN_MODEL_PRICE,
    default_model,
    estimate_cost,
    is_local_endpoint,
    lookup,
    matched_key,
    price_for,
)
from llm_abstraction.provider import (
    AnthropicProvider,
    LLMAbstraction,
    OpenAIProvider,
    _claude_takes_effort,
)

REPO = Path(__file__).resolve().parent.parent
PAID_PROVIDERS = sorted(set(MODEL_SETTINGS) - FREE_PROVIDERS)


def _clear_model_env(monkeypatch):
    for env_names, _ in MODEL_SETTINGS.values():
        for name in env_names:
            monkeypatch.delenv(name, raising=False)


# -- every model we ship or document is priced --------------------------------

@pytest.mark.parametrize("provider", PAID_PROVIDERS)
def test_every_paid_provider_default_is_priced(provider, monkeypatch):
    _clear_model_env(monkeypatch)
    model = default_model(provider)
    assert lookup(model) is not None, f"no price for {provider}'s default model {model!r}"


def _documented_paid_models():
    """Model names set for a paid provider in the sample config and docs."""
    found = set()
    pattern = re.compile(r"^\s*(?:export\s+)?(ANTHROPIC_MODEL|GEMINI_MODEL)=\"?([\w.\-@/]+)", re.M)
    for path in [REPO / ".env.example", REPO / "README.md", *sorted((REPO / "docs").glob("*.md"))]:
        if path.exists():
            for _, model in pattern.findall(path.read_text(encoding="utf-8")):
                found.add(model)
    return sorted(found)


@pytest.mark.parametrize("model", _documented_paid_models() or ["claude-opus-5-5"])
def test_documented_paid_models_are_priced(model):
    assert lookup(model) is not None, f"docs name {model!r} but the price table can't price it"


def test_table_is_dated_and_sane():
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", pricing.PRICES_CHECKED)
    for model, price in PRICES.items():
        assert 0 < price.input_per_m <= price.output_per_m, model


# -- matching ------------------------------------------------------------------

@pytest.mark.parametrize("model, key", [
    ("gpt-4o-mini-2024-07-18", "gpt-4o-mini"),
    ("gpt-4o-2024-08-06", "gpt-4o"),
    ("claude-sonnet-4-20250514", "claude-sonnet-4"),
    ("claude-haiku-4-5-20251001", "claude-haiku-4-5"),
    ("claude-opus-5-5", "claude-opus-5-5"),
    ("anthropic.claude-opus-5-5", "claude-opus-5-5"),
    ("models/gemini-2.5-flash", "gemini-2.5-flash"),
    ("gemini-2.5-flash-latest", "gemini-2.5-flash"),
    ("gemini-2.0-flash-001", "gemini-2.0-flash"),
    ("GPT-4o", "gpt-4o"),
])
def test_dated_and_tagged_names_find_their_model(model, key):
    assert matched_key(model) == key


@pytest.mark.parametrize("model, wrong_key", [
    ("gpt-4.1-mini", "gpt-4"),
    ("gpt-4.1", "gpt-4"),
    ("gpt-4o", "gpt-4"),
    ("gpt-5-mini", "gpt-5"),
    ("claude-sonnet-4-6", "claude-sonnet-4"),
])
def test_a_different_model_is_never_priced_as_its_prefix(model, wrong_key):
    assert matched_key(model) not in (None, wrong_key)


@pytest.mark.parametrize("model", ["claude-sonnet-4-5", "claude-opus-4-1", "gpt-4o-mini-tts-x", "llama3"])
def test_unknown_names_are_not_guessed(model):
    assert lookup(model) is None


def test_unknown_model_costs_the_top_rate_and_is_flagged():
    price, known = price_for("brand-new-model")
    assert known is False
    assert price == UNKNOWN_MODEL_PRICE
    assert UNKNOWN_MODEL_PRICE.input_per_m == max(p.input_per_m for p in PRICES.values())
    assert UNKNOWN_MODEL_PRICE.output_per_m == max(p.output_per_m for p in PRICES.values())
    assert estimate_cost("brand-new-model", 1000, 1000) > estimate_cost("claude-opus-5-5", 1000, 1000)


def test_prices_per_million():
    # claude-opus-5-5: $4 in, $20 out per 1M tokens
    assert estimate_cost("claude-opus-5-5", 1_000_000, 0) == pytest.approx(4.0)
    assert estimate_cost("claude-opus-5-5", 0, 1_000_000) == pytest.approx(20.0)
    assert estimate_cost("gpt-4o-mini", 100_000, 20_000) == pytest.approx(0.015 + 0.012)


# -- model per provider --------------------------------------------------------

def test_each_provider_reads_its_own_model_setting(monkeypatch):
    _clear_model_env(monkeypatch)
    monkeypatch.setenv("OPENAI_MODEL", "gpt-4o-mini")
    monkeypatch.setenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
    assert default_model("openai") == "gpt-4o-mini"
    assert default_model("anthropic") == "claude-haiku-5-5"
    assert default_model("gemini") == MODEL_SETTINGS["gemini"][1]


def test_ollama_still_honours_openai_model(monkeypatch):
    _clear_model_env(monkeypatch)
    monkeypatch.setenv("OPENAI_MODEL", "long-gemma")
    assert default_model("ollama") == "long-gemma"
    monkeypatch.setenv("OLLAMA_MODEL", "llama3.2")
    assert default_model("ollama") == "llama3.2"


def test_anthropic_never_gets_an_openai_model_name(monkeypatch):
    _clear_model_env(monkeypatch)
    monkeypatch.setenv("OPENAI_MODEL", "gpt-3.5-turbo")
    llm = LLMAbstraction(provider="anthropic", api_key="test-key")
    assert llm.provider.model == default_model("anthropic")
    assert llm.model == llm.provider.model


def test_explicit_model_wins(monkeypatch):
    _clear_model_env(monkeypatch)
    llm = LLMAbstraction(provider="anthropic", model="claude-sonnet-5-5", api_key="test-key")
    assert llm.provider.model == "claude-sonnet-5-5"


# -- free endpoints ------------------------------------------------------------

@pytest.mark.parametrize("url, local", [
    ("http://127.0.0.1:11434/v1", True),
    ("http://localhost:8000/v1", True),
    ("http://192.168.1.20:11434/v1", True),
    ("http://ollama:11434/v1", True),
    ("https://api.openai.com/v1", False),
    ("https://example.com/v1", False),
    (None, False),
])
def test_local_endpoints(url, local):
    assert is_local_endpoint(url) is local


def test_openai_compatible_local_server_is_free():
    provider = OpenAIProvider("long-gemma", api_key="x", api_base="http://127.0.0.1:11434/v1")
    assert provider._cost(10_000, 10_000) == 0.0
    paid = OpenAIProvider("long-gemma", api_key="x", api_base="https://api.openai.com/v1")
    assert paid._cost(10_000, 10_000) == pytest.approx(UNKNOWN_MODEL_PRICE.cost(10_000, 10_000))


# -- the Anthropic request -----------------------------------------------------

def test_anthropic_request_sends_no_sampling_parameters():
    provider = AnthropicProvider("claude-opus-5-5", api_key="x")
    kwargs = provider._request_kwargs([{"role": "user", "content": "hi"}], None)
    assert "temperature" not in kwargs and "top_p" not in kwargs and "top_k" not in kwargs
    assert kwargs["max_tokens"] == 1024
    assert kwargs["output_config"] == {"effort": "low"}


def test_effort_only_where_the_model_takes_it(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_EFFORT", raising=False)
    old = AnthropicProvider("claude-haiku-4-5", api_key="x")
    assert "output_config" not in old._request_kwargs([{"role": "user", "content": "hi"}], 50)
    monkeypatch.setenv("ANTHROPIC_EFFORT", "none")
    off = AnthropicProvider("claude-opus-5-5", api_key="x")
    assert "output_config" not in off._request_kwargs([{"role": "user", "content": "hi"}], 50)


@pytest.mark.parametrize("model, takes", [
    ("claude-opus-5-5", True),
    ("claude-sonnet-4-6", True),
    ("claude-haiku-5-5", True),
    ("claude-opus-4-5", True),
    ("claude-fable-5-2", True),
    ("claude-sonnet-4-5", False),
    ("claude-haiku-4-5", False),
    ("claude-sonnet-4-20250514", False),
    ("gpt-4o", False),
])
def test_claude_takes_effort(model, takes):
    assert _claude_takes_effort(model) is takes
