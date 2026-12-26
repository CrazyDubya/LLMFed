"""Shared LLM client wrapper for game_service features.

Owns the cached LLM provider singleton, policy gating, replay-tape integration,
and a lazy-prompt helper for features that track whether a reply came from the
LLM or a template fallback.
"""

import logging
from typing import Callable, Optional, Tuple

from game_service import llm_policy, llm_tape

logger = logging.getLogger(__name__)

# Cache the LLM instance to avoid repeated initialization
_llm_instance = None


def _get_llm():
    """Get or create the LLM singleton. Returns None if unavailable."""
    global _llm_instance
    if _llm_instance is not None:
        return _llm_instance
    try:
        from llm_abstraction.provider import get_llm
        _llm_instance = get_llm()
        return _llm_instance
    except Exception as e:
        logger.debug("LLM not available: %s", e)
        return None


def llm_call(system_msg: str, user_msg: str, fallback: str,
             temperature: float = 0.8, max_tokens: int = 200,
             feature: str = "character_agency") -> str:
    """Call the LLM with a system/user prompt pair. Returns fallback on any failure.

    ``feature`` names the call for the per-world LLM policy (see
    ``game_service.llm_policy``); a world that has it off, or has spent its
    daily budget, gets the fallback.
    """
    if not llm_policy.allowed(feature):
        return fallback

    def call() -> Optional[str]:
        llm = _get_llm()
        if not llm:
            return None
        try:
            response = llm.generate(
                user_msg, system_message=system_msg,
                temperature=temperature, max_tokens=max_tokens,
            )
            if response and response.content and len(response.content.strip()) > 10:
                return response.content.strip()
        except Exception as e:
            logger.debug("LLM call failed, using fallback: %s", e)
        return None

    # Inside a seeded game day a replay reads the reply its original got.
    reply = llm_tape.reply(feature, system_msg, user_msg, call, llm_policy.within_budget)
    return fallback if reply is None else reply


def llm_call_with_status(
    prompt_builder: Callable[[], Tuple[str, str]],
    fallback: str,
    *,
    temperature: float = 0.8,
    max_tokens: int = 200,
    feature: str = "character_agency",
    strip_reply: bool = False,
) -> Tuple[str, bool]:
    """Call the LLM only when ``feature`` is allowed, returning ``(reply, from_ai)``.

    ``prompt_builder`` is invoked lazily after ``llm_policy.allowed(feature)``
    succeeds so callers skip database queries and prompt assembly when the
    feature is disabled or over budget.
    """
    if not llm_policy.allowed(feature):
        return fallback, False
    system_msg, user_msg = prompt_builder()
    reply = llm_call(
        system_msg, user_msg, fallback,
        temperature=temperature, max_tokens=max_tokens, feature=feature,
    )
    if strip_reply:
        reply = (reply or "").strip() or fallback
    return reply, reply != fallback
