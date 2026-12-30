"""Unit tests for the shared game_service.llm_client module."""

from types import SimpleNamespace

import pytest

from game_service import llm_client, llm_policy


def test_llm_call_with_status_skips_prompt_builder_when_disallowed(monkeypatch):
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: False)

    def should_not_run():
        pytest.fail("prompt_builder must not run when llm_policy.allowed returns False")

    reply, from_ai = llm_client.llm_call_with_status(
        should_not_run, "template fallback", feature="backstage_talk",
    )
    assert reply == "template fallback"
    assert from_ai is False


def test_llm_call_with_status_returns_ai_reply_and_status(monkeypatch):
    seen = {}

    def fake_call(system_msg, user_msg, fallback, **kwargs):
        seen.update(system=system_msg, user=user_msg, fallback=fallback, **kwargs)
        return "AI voiced response line."

    monkeypatch.setattr(llm_policy, "allowed", lambda feature: feature == "backstage_talk")
    monkeypatch.setattr(llm_client, "llm_call", fake_call)

    reply, from_ai = llm_client.llm_call_with_status(
        lambda: ("sys", "usr"),
        "fallback line",
        temperature=0.6,
        max_tokens=150,
        feature="backstage_talk",
    )
    assert reply == "AI voiced response line."
    assert from_ai is True
    assert seen == {
        "system": "sys",
        "user": "usr",
        "fallback": "fallback line",
        "temperature": 0.6,
        "max_tokens": 150,
        "feature": "backstage_talk",
    }


def test_llm_call_with_status_returns_false_when_reply_equals_fallback(monkeypatch):
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: True)
    monkeypatch.setattr(llm_client, "llm_call", lambda *args, **kwargs: "same fallback")

    reply, from_ai = llm_client.llm_call_with_status(
        lambda: ("sys", "usr"), "same fallback", feature="backstage_talk",
    )
    assert reply == "same fallback"
    assert from_ai is False


def test_llm_call_with_status_strip_reply_handles_whitespace_and_empty(monkeypatch):
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: True)

    monkeypatch.setattr(llm_client, "llm_call", lambda *args, **kwargs: "   ")
    reply, from_ai = llm_client.llm_call_with_status(
        lambda: ("sys", "usr"), "fallback", feature="business_exec", strip_reply=True,
    )
    assert reply == "fallback"
    assert from_ai is False

    monkeypatch.setattr(llm_client, "llm_call", lambda *args, **kwargs: "  \"Deal is on.\"  ")
    reply, from_ai = llm_client.llm_call_with_status(
        lambda: ("sys", "usr"), "fallback", feature="business_exec", strip_reply=True,
    )
    assert reply == "\"Deal is on.\""
    assert from_ai is True


def test_llm_call_enforces_min_length_and_falls_back_on_error(monkeypatch):
    monkeypatch.setattr(llm_policy, "allowed", lambda feature: True)

    class ShortLLM:
        def generate(self, *args, **kwargs):
            return SimpleNamespace(content="  too short")  # 9 chars stripped

    monkeypatch.setattr(llm_client, "_get_llm", lambda: ShortLLM())
    assert llm_client.llm_call("sys", "usr", "fallback") == "fallback"

    class GoodLLM:
        def generate(self, *args, **kwargs):
            return SimpleNamespace(content="  This response is long enough.  ")

    monkeypatch.setattr(llm_client, "_get_llm", lambda: GoodLLM())
    assert llm_client.llm_call("sys", "usr", "fallback") == "This response is long enough."

    class BrokenLLM:
        def generate(self, *args, **kwargs):
            raise RuntimeError("boom")

    monkeypatch.setattr(llm_client, "_get_llm", lambda: BrokenLLM())
    assert llm_client.llm_call("sys", "usr", "fallback") == "fallback"
