"""Tests for automatic provider fallback and live connectivity probes."""

from unittest.mock import Mock, patch

import httpx

from llm_abstraction.provider import (
    AnthropicProvider,
    DEFAULT_FALLBACK_PROVIDERS,
    FakeProvider,
    GeminiProvider,
    LLMAbstraction,
    OllamaProvider,
    OpenAIProvider,
    probe_providers,
)


def test_default_fallback_chain_order():
    assert DEFAULT_FALLBACK_PROVIDERS == ["ollama", "openai", "anthropic", "gemini"]
    llm = LLMAbstraction(provider="auto")
    assert llm.fallback_providers == ["ollama", "openai", "anthropic", "gemini"]


def test_auto_fallback_initializes_anthropic_when_ollama_and_openai_unavailable():
    with (
        patch.object(OllamaProvider, "validate_config", return_value=False),
        patch.object(OpenAIProvider, "validate_config", return_value=False),
        patch.object(AnthropicProvider, "validate_config", return_value=True),
    ):
        llm = LLMAbstraction(provider="auto")
        assert isinstance(llm.provider, AnthropicProvider)


def test_auto_fallback_initializes_gemini_when_earlier_providers_unavailable():
    with (
        patch.object(OllamaProvider, "validate_config", return_value=False),
        patch.object(OpenAIProvider, "validate_config", return_value=False),
        patch.object(AnthropicProvider, "validate_config", return_value=False),
        patch.object(GeminiProvider, "validate_config", return_value=True),
    ):
        llm = LLMAbstraction(provider="auto")
        assert isinstance(llm.provider, GeminiProvider)


def test_openai_connectivity_probe(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    unconfigured = OpenAIProvider(model="gpt-4o-mini", api_base="https://api.openai.com/v1")
    res = unconfigured.check_connectivity()
    assert res["configured"] is False
    assert res["reachable"] is False

    provider = OpenAIProvider(model="gpt-4o-mini", api_key="sk-secret-123", api_base="https://api.openai.com/v1")
    ok_resp = Mock(status_code=200)
    with patch("httpx.get", return_value=ok_resp) as mock_get:
        res = provider.check_connectivity(timeout=3.0)
    assert res["configured"] is True
    assert res["reachable"] is True
    assert isinstance(res["latency_ms"], float)
    assert res["detail"] is None
    mock_get.assert_called_once_with(
        "https://api.openai.com/v1/models",
        headers={"Authorization": "Bearer sk-secret-123"},
        timeout=3.0,
    )

    with patch("httpx.get", return_value=Mock(status_code=401)):
        bad = provider.check_connectivity()
    assert bad["reachable"] is False
    assert "Authentication failed" in bad["detail"]
    assert "sk-secret-123" not in bad["detail"]

    with patch("httpx.get", side_effect=httpx.TimeoutException("timed out")):
        timed_out = provider.check_connectivity()
    assert timed_out["reachable"] is False
    assert timed_out["detail"] == "Connection timed out"


def test_anthropic_connectivity_probe(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    unconfigured = AnthropicProvider(model="claude-sonnet-4-20250514")
    assert unconfigured.check_connectivity()["configured"] is False

    provider = AnthropicProvider(model="claude-sonnet-4-20250514", api_key="ant-key-xyz")
    with patch("httpx.get", return_value=Mock(status_code=200)) as mock_get:
        res = provider.check_connectivity(timeout=10.0)
    assert res["reachable"] is True
    # Timeout is bounded to 5.0 seconds.
    assert mock_get.call_args.kwargs["timeout"] == 5.0
    assert mock_get.call_args.args[0] == "https://api.anthropic.com/v1/models"
    assert mock_get.call_args.kwargs["headers"]["x-api-key"] == "ant-key-xyz"


def test_gemini_connectivity_probe(monkeypatch):
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    unconfigured = GeminiProvider(model="gemini-2.0-flash")
    assert unconfigured.check_connectivity()["configured"] is False

    provider = GeminiProvider(model="gemini-2.0-flash", api_key="gem-key-xyz")
    with patch("httpx.get", return_value=Mock(status_code=200)) as mock_get:
        res = provider.check_connectivity()
    assert res["reachable"] is True
    assert mock_get.call_args.args[0] == "https://generativelanguage.googleapis.com/v1beta/models"
    assert mock_get.call_args.kwargs["headers"]["x-goog-api-key"] == "gem-key-xyz"

    with patch("httpx.get", return_value=Mock(status_code=403)):
        denied = provider.check_connectivity()
    assert denied["reachable"] is False
    assert "Authentication failed" in denied["detail"]


def test_ollama_and_fake_connectivity_probes():
    ollama = OllamaProvider(model="long-gemma", api_base="http://127.0.0.1:11434")
    with patch("httpx.get", return_value=Mock(status_code=200)):
        assert ollama.check_connectivity()["reachable"] is True
    with patch("httpx.get", side_effect=OSError("refused")):
        res = ollama.check_connectivity()
        assert res["reachable"] is False
        assert res["configured"] is True

    fake = FakeProvider(model="fake")
    fake_res = fake.check_connectivity()
    assert fake_res["reachable"] is True
    assert fake_res["latency_ms"] == 0.0


def test_probe_providers_auto_and_explicit(monkeypatch):
    monkeypatch.setenv("LLMFED_LLM_PROVIDER", "fake")
    res = probe_providers()
    assert res["ok"] is True
    assert res["active_provider"] == "fake"
    assert [p["provider"] for p in res["providers"]] == ["fake"]

    monkeypatch.setenv("LLMFED_LLM_PROVIDER", "auto")
    with (
        patch.object(
            OllamaProvider,
            "check_connectivity",
            return_value={"provider": "ollama", "model": "m", "configured": True, "reachable": False, "latency_ms": 5.0, "detail": "down"},
        ),
        patch.object(
            OpenAIProvider,
            "check_connectivity",
            return_value={"provider": "openai", "model": "m", "configured": False, "reachable": False, "latency_ms": None, "detail": "no key"},
        ),
        patch.object(
            AnthropicProvider,
            "check_connectivity",
            return_value={"provider": "anthropic", "model": "m", "configured": True, "reachable": True, "latency_ms": 42.1, "detail": None},
        ),
        patch.object(
            GeminiProvider,
            "check_connectivity",
            return_value={"provider": "gemini", "model": "m", "configured": False, "reachable": False, "latency_ms": None, "detail": "no key"},
        ),
    ):
        auto_res = probe_providers()
    assert auto_res["ok"] is True
    assert auto_res["active_provider"] == "anthropic"
    assert [p["provider"] for p in auto_res["providers"]] == ["ollama", "openai", "anthropic", "gemini"]
