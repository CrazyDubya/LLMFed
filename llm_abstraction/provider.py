import threading
"""
LLM Abstraction Layer

Provides a unified interface for interacting with different LLM providers
(OpenAI, Ollama, Anthropic, Gemini) with consistent error handling,
retry logic, circuit breaking, streaming, and cost tracking.
"""

from abc import ABC, abstractmethod
from contextlib import contextmanager
import contextvars
from typing import Dict, List, Optional, Any, Iterator, Tuple
from dataclasses import dataclass, field
import asyncio
import json
import logging
import os
import time

from llm_abstraction.secrets import fingerprint_secret, redact_secrets

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Error taxonomy — lets callers distinguish transient from permanent failures
# ---------------------------------------------------------------------------


class LLMError(Exception):
    """Base class for all LLM-related errors."""


class LLMTransientError(LLMError):
    """Transient error — safe to retry (timeout, rate-limit, 5xx)."""


class LLMPermanentError(LLMError):
    """Permanent error — do NOT retry (auth, bad config, invalid request)."""


class LLMCircuitOpenError(LLMTransientError):
    """The circuit breaker is open for this provider."""


def _classify_llm_error(exc: Exception) -> LLMError:
    """Wrap a provider SDK exception into the appropriate LLMError subclass."""
    msg = redact_secrets(str(exc))
    exc_type = type(exc).__name__

    def _wrap(err: LLMError) -> LLMError:
        err.__cause__ = exc
        return err

    # Auth / config errors are permanent
    if any(tok in msg.lower() for tok in ("auth", "api key", "api_key", "unauthorized", "forbidden", "invalid_api_key")):
        return _wrap(LLMPermanentError(f"Authentication/config error: {msg}"))
    if any(tok in exc_type.lower() for tok in ("auth", "permission")):
        return _wrap(LLMPermanentError(f"{exc_type}: {msg}"))

    # Rate-limit / timeout / connection errors are transient
    if any(tok in msg.lower() for tok in ("rate", "timeout", "timed out", "connection", "503", "529")):
        return _wrap(LLMTransientError(f"Transient error: {msg}"))
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return _wrap(LLMTransientError(f"Transient error: {msg}"))

    # Default: treat as transient so the circuit breaker can handle it
    return _wrap(LLMTransientError(f"Unknown LLM error: {msg}"))


# ---------------------------------------------------------------------------
# Prices live in llm_abstraction/pricing.py (dated table, safe rate for
# unknown models). Re-exported here for older imports.
# ---------------------------------------------------------------------------
from llm_abstraction.pricing import (  # noqa: E402
    default_model,
    estimate_cost,
    is_local_endpoint,
    is_priced,
    worst_case_cost,
)

# Output allowed when a caller passes no max_tokens, for the pre-call spend
# check of providers with no cap of their own.
GUARD_DEFAULT_OUTPUT_TOKENS = 4096


def estimate_prompt_tokens(messages: List["LLMMessage"]) -> int:
    """A deliberately high token count for ``messages``: one token per three
    characters plus a little per message. Real counts are usually lower."""
    total = 0
    for msg in messages:
        total += -(-len(msg.content or "") // 3) + 4
    return total


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------


@dataclass
class LLMMessage:
    """Represents a message in an LLM conversation."""

    role: str  # "system", "user", "assistant"
    content: str


@dataclass
class LLMResponse:
    """Standardized LLM response format."""

    content: str
    model: str
    usage: Optional[Dict[str, int]] = None
    finish_reason: Optional[str] = None
    raw_response: Optional[Any] = None
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    cached: bool = False
    # False when the provider charges for this model but the price table
    # doesn't know it; cost_usd then uses the table's highest rate.
    price_known: bool = True


@dataclass
class StreamChunk:
    """A single chunk from a streaming LLM response."""

    content: str
    finish_reason: Optional[str] = None
    model: Optional[str] = None


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------


class CircuitBreaker:
    """Simple circuit breaker: opens after *threshold* failures in a row,
    re-closes after *cooldown_seconds* elapse."""

    def __init__(self, threshold: int = 3, cooldown_seconds: float = 60.0):
        self.threshold = threshold
        self.cooldown_seconds = cooldown_seconds
        self._failures: int = 0
        self._opened_at: Optional[float] = None

    @property
    def is_open(self) -> bool:
        if self._opened_at is None:
            return False
        if time.monotonic() - self._opened_at >= self.cooldown_seconds:
            # Half-open: allow a probe
            return False
        return True

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self, permanent: bool = False) -> None:
        """Record a failure. Only transient failures (permanent=False) count
        toward opening the circuit; permanent errors are config problems that
        retrying won't fix."""
        if permanent:
            return
        self._failures += 1
        if self._failures >= self.threshold:
            self._opened_at = time.monotonic()
            logger.warning(
                "Circuit breaker opened after %d consecutive failures", self._failures
            )


# ---------------------------------------------------------------------------
# Retry helper
# ---------------------------------------------------------------------------


def _retry_with_backoff(
    fn,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retryable_exceptions: tuple = (Exception,),
):
    """Call *fn* with exponential backoff (sync). Returns the first successful result."""
    last_exc = None
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except retryable_exceptions as e:
            last_exc = e
            if isinstance(_classify_llm_error(e), LLMPermanentError):
                break  # auth/config errors: retrying cannot help
            if attempt == max_retries:
                break
            delay = min(base_delay * (2**attempt), max_delay)
            logger.warning(
                "Retry %d/%d after %.1fs: %s", attempt + 1, max_retries, delay, e
            )
            time.sleep(delay)
    raise last_exc  # type: ignore[misc]


async def _async_retry_with_backoff(
    fn,
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 30.0,
    retryable_exceptions: tuple = (Exception,),
):
    """Call async *fn* with exponential backoff using ``asyncio.sleep``
    so the event loop is never blocked."""
    import asyncio

    last_exc = None
    for attempt in range(max_retries + 1):
        try:
            return await fn()
        except retryable_exceptions as e:
            last_exc = e
            if isinstance(_classify_llm_error(e), LLMPermanentError):
                break  # auth/config errors: retrying cannot help
            if attempt == max_retries:
                break
            delay = min(base_delay * (2**attempt), max_delay)
            logger.warning(
                "Async retry %d/%d after %.1fs: %s", attempt + 1, max_retries, delay, e
            )
            await asyncio.sleep(delay)
    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Provider base
# ---------------------------------------------------------------------------


class LLMProviderBase(ABC):
    """Base class for LLM providers."""

    def __init__(self, model: str, **kwargs):
        self.model = model
        self.config = kwargs
        self.circuit = CircuitBreaker(
            threshold=kwargs.get("circuit_threshold", 3),
            cooldown_seconds=kwargs.get("circuit_cooldown", 60.0),
        )
        self.max_retries: int = kwargs.get("max_retries", 2)

    @abstractmethod
    def generate(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        """Generate a completion from the LLM."""

    def generate_stream(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> Iterator[StreamChunk]:
        """Stream completion tokens. Override in providers that support it."""
        # Default: yield the entire response as one chunk
        resp = self.generate(messages, temperature, max_tokens, **kwargs)
        yield StreamChunk(
            content=resp.content, finish_reason=resp.finish_reason, model=resp.model
        )

    async def generate_async(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        """Async facade — runs the sync .generate() in a thread executor
        so the event loop is never blocked. Override in providers with a
        native async client."""
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(
            None, lambda: self.generate(messages, temperature, max_tokens, **kwargs)
        )

    @abstractmethod
    def validate_config(self, live: bool = False) -> bool:
        """Validate that the provider is properly configured.

        When ``live=True``, performs a live network check against the provider's
        endpoint (without generating tokens) to verify credentials and connectivity.
        """

    def test_connection(self) -> Dict[str, Any]:
        """Run a live connection check and return ``{ok, latency_ms, detail}``."""
        t0 = time.monotonic()
        api_key = getattr(self, "api_key", None)
        try:
            ok = self.validate_config(live=True)
            latency_ms = int(round((time.monotonic() - t0) * 1000))
            if ok:
                return {"ok": True, "latency_ms": latency_ms, "detail": f"Connected in {latency_ms} ms"}
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "detail": "Provider rejected credentials or endpoint was unreachable.",
            }
        except Exception as exc:
            latency_ms = int(round((time.monotonic() - t0) * 1000))
            return {
                "ok": False,
                "latency_ms": latency_ms,
                "detail": redact_secrets(str(exc), (api_key,)),
            }

    def worst_case_cost(self, messages: List[LLMMessage], max_tokens: Optional[int]) -> float:
        """The most this call could cost, in USD, before it is sent.

        Local providers cost nothing; paid providers override this.
        """
        return 0.0


# ---------------------------------------------------------------------------
# OpenAI provider
# ---------------------------------------------------------------------------


class OpenAIProvider(LLMProviderBase):
    """OpenAI API provider (also works for any OpenAI-compatible endpoint)."""

    def __init__(self, model: str, api_key: Optional[str] = None, **kwargs):
        super().__init__(model, **kwargs)
        self.api_key = api_key or os.getenv("OPENAI_API_KEY")
        self.api_base = kwargs.get("api_base") or os.getenv(
            "OPENAI_API_BASE", "https://api.openai.com/v1"
        )
        # A local OpenAI-compatible server (Ollama's /v1 and the like) is free.
        self.free = is_local_endpoint(self.api_base)

    def _cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        if self.free:
            return 0.0
        return estimate_cost(self.model, prompt_tokens, completion_tokens)

    def worst_case_cost(self, messages: List[LLMMessage], max_tokens: Optional[int]) -> float:
        if self.free:
            return 0.0
        return worst_case_cost(self.model, estimate_prompt_tokens(messages),
                               max_tokens or GUARD_DEFAULT_OUTPUT_TOKENS)

    def validate_config(self, live: bool = False) -> bool:
        if not self.api_key or not str(self.api_key).strip():
            return False
        if not live:
            return True
        try:
            import httpx

            base = (self.api_base or "https://api.openai.com/v1").rstrip("/")
            resp = httpx.get(
                f"{base}/models",
                headers={"Authorization": f"Bearer {self.api_key}"},
                timeout=5.0,
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("OpenAI live validation failed: %s", redact_secrets(str(exc), (self.api_key,)))
            return False

    def generate(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        if self.circuit.is_open:
            raise LLMCircuitOpenError(f"OpenAI circuit breaker is open for {self.model}")

        t0 = time.monotonic()

        def _call():
            import openai

            client = openai.OpenAI(api_key=self.api_key, base_url=self.api_base)
            openai_messages = [
                {"role": msg.role, "content": msg.content} for msg in messages
            ]
            return client.chat.completions.create(
                model=self.model,
                messages=openai_messages,
                temperature=temperature,
                max_tokens=max_tokens,
            )

        try:
            response = _retry_with_backoff(
                _call, max_retries=self.max_retries
            )
            self.circuit.record_success()
        except Exception as exc:
            classified = _classify_llm_error(exc)
            self.circuit.record_failure(permanent=isinstance(classified, LLMPermanentError))
            raise classified from exc

        choice = response.choices[0]
        usage_dict = None
        prompt_tokens = completion_tokens = 0
        if response.usage:
            prompt_tokens = response.usage.prompt_tokens
            completion_tokens = response.usage.completion_tokens
            usage_dict = {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": response.usage.total_tokens,
            }

        return LLMResponse(
            content=choice.message.content,
            model=response.model,
            usage=usage_dict,
            finish_reason=choice.finish_reason,
            raw_response=response,
            cost_usd=self._cost(prompt_tokens, completion_tokens),
            price_known=self.free or is_priced(self.model),
            latency_ms=(time.monotonic() - t0) * 1000,
        )

    def generate_stream(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> Iterator[StreamChunk]:
        if self.circuit.is_open:
            raise LLMCircuitOpenError(f"OpenAI circuit breaker is open for {self.model}")

        import openai

        client = openai.OpenAI(api_key=self.api_key, base_url=self.api_base)
        openai_messages = [
            {"role": msg.role, "content": msg.content} for msg in messages
        ]
        try:
            stream = client.chat.completions.create(
                model=self.model,
                messages=openai_messages,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            )
            self.circuit.record_success()
            for chunk in stream:
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta and delta.content:
                    yield StreamChunk(
                        content=delta.content,
                        finish_reason=chunk.choices[0].finish_reason,
                        model=chunk.model,
                    )
        except Exception as exc:
            classified = _classify_llm_error(exc)
            self.circuit.record_failure(permanent=isinstance(classified, LLMPermanentError))
            raise classified from exc


# ---------------------------------------------------------------------------
# Ollama provider
# ---------------------------------------------------------------------------


class OllamaProvider(LLMProviderBase):
    """Ollama local LLM provider."""

    def __init__(self, model: str, **kwargs):
        super().__init__(model, **kwargs)
        self.api_base = kwargs.get("api_base") or os.getenv(
            "OLLAMA_API_BASE", "http://127.0.0.1:11434"
        )

    def validate_config(self, live: bool = False) -> bool:
        try:
            import httpx

            base = (self.api_base or "http://127.0.0.1:11434").rstrip("/")
            response = httpx.get(f"{base}/api/tags", timeout=5.0 if live else 2.0)
            return response.status_code == 200
        except Exception:
            return False

    def generate(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        if self.circuit.is_open:
            raise LLMCircuitOpenError(f"Ollama circuit breaker is open for {self.model}")

        t0 = time.monotonic()

        def _call():
            import httpx

            prompt = "\n".join(f"{msg.role}: {msg.content}" for msg in messages)
            payload: Dict[str, Any] = {
                "model": self.model,
                "prompt": prompt,
                "temperature": temperature,
                "stream": False,
            }
            if max_tokens:
                payload["max_tokens"] = max_tokens

            resp = httpx.post(
                f"{self.api_base}/api/generate", json=payload, timeout=60.0
            )
            resp.raise_for_status()
            return resp.json()

        try:
            data = _retry_with_backoff(_call, max_retries=self.max_retries)
            self.circuit.record_success()
        except Exception as exc:
            classified = _classify_llm_error(exc)
            self.circuit.record_failure(permanent=isinstance(classified, LLMPermanentError))
            raise classified from exc

        return LLMResponse(
            content=data.get("response", ""),
            model=self.model,
            finish_reason="stop",
            raw_response=data,
            latency_ms=(time.monotonic() - t0) * 1000,
        )


# ---------------------------------------------------------------------------
# Anthropic provider
# ---------------------------------------------------------------------------


def _claude_takes_effort(model: str) -> bool:
    """Claude Opus 4.5, and every Claude model from 4.6 on, take ``effort``."""
    import re

    m = re.search(r"claude-(opus|sonnet|haiku|fable|mythos)-(\d+)(?:-(\d+))?(?![0-9])", model or "")
    if not m:
        return False
    family, major, minor = m.group(1), int(m.group(2)), int(m.group(3) or 0)
    if minor > 31:  # a date suffix, e.g. claude-sonnet-4-20250514
        minor = 0
    if family == "opus" and (major, minor) == (4, 5):
        return True
    return (major, minor) >= (4, 6)


# About 512 tokens at four characters a token: the shortest system prompt
# worth marking for caching.
CACHE_MIN_SYSTEM_CHARS = 2048


def _token_count(usage: Any, name: str) -> int:
    """A token count from an SDK usage object; 0 when it is missing or not a number."""
    value = getattr(usage, name, 0)
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


class AnthropicProvider(LLMProviderBase):
    """Anthropic Claude API provider."""

    def __init__(self, model: str, api_key: Optional[str] = None, **kwargs):
        super().__init__(model, **kwargs)
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        # Game text (promos, commentary, a booker's pick) is short and
        # doesn't need long reasoning, so ask for low effort where the model
        # takes it. ANTHROPIC_EFFORT overrides; "none" sends no setting.
        self.effort = (kwargs.get("effort") or os.getenv("ANTHROPIC_EFFORT") or "low").strip().lower()
        # Prompt caching for long system prompts (a wrestler's character
        # prompt is sent again for each promo, reaction and decision that
        # day). ANTHROPIC_PROMPT_CACHE=off turns it off.
        setting = str(kwargs.get("prompt_cache") or os.getenv("ANTHROPIC_PROMPT_CACHE") or "on")
        self.prompt_cache = setting.strip().lower() not in ("off", "0", "false", "no")

    def validate_config(self, live: bool = False) -> bool:
        if not self.api_key or not str(self.api_key).strip():
            return False
        if not live:
            return True
        try:
            import httpx

            base = (self.config.get("api_base") or "https://api.anthropic.com").rstrip("/")
            resp = httpx.get(
                f"{base}/v1/models",
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                },
                timeout=5.0,
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("Anthropic live validation failed: %s", redact_secrets(str(exc), (self.api_key,)))
            return False

    def worst_case_cost(self, messages: List[LLMMessage], max_tokens: Optional[int]) -> float:
        # The request below sends max_tokens or 1024, so that is the output cap.
        return worst_case_cost(self.model, estimate_prompt_tokens(messages), max_tokens or 1024)

    def _system_param(self, system_msg: str) -> Any:
        """The system prompt, marked for caching when it is long enough to cache.

        Claude caches a prefix of at least 512 tokens on current models (more
        on some older ones); a shorter one is sent as plain text, since it
        would not be cached anyway.
        """
        if self.prompt_cache and len(system_msg) >= CACHE_MIN_SYSTEM_CHARS:
            return [{"type": "text", "text": system_msg, "cache_control": {"type": "ephemeral"}}]
        return system_msg

    def _request_kwargs(self, conv_messages: List[Dict[str, Any]], max_tokens: Optional[int]) -> Dict[str, Any]:
        # No temperature: the anthropic SDK from 2.0 sends API version
        # 2026-10-21, which rejects temperature, top_p and top_k on every
        # model (and the SDK no longer takes them).
        kwargs: Dict[str, Any] = {
            "model": self.model,
            "messages": conv_messages,
            "max_tokens": max_tokens or 1024,
        }
        if self.effort and self.effort != "none" and _claude_takes_effort(self.model):
            kwargs["output_config"] = {"effort": self.effort}
        return kwargs

    def generate(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        if self.circuit.is_open:
            raise LLMCircuitOpenError(
                f"Anthropic circuit breaker is open for {self.model}"
            )

        t0 = time.monotonic()

        def _call():
            import anthropic

            client = anthropic.Anthropic(api_key=self.api_key)

            # Separate system message from conversation messages
            system_msg = None
            conv_messages = []
            for msg in messages:
                if msg.role == "system":
                    system_msg = msg.content
                else:
                    conv_messages.append({"role": msg.role, "content": msg.content})

            # Ensure at least one user message
            if not conv_messages:
                conv_messages = [{"role": "user", "content": ""}]

            create_kwargs = self._request_kwargs(conv_messages, max_tokens)
            if system_msg:
                create_kwargs["system"] = self._system_param(system_msg)

            return client.messages.create(**create_kwargs)

        try:
            response = _retry_with_backoff(
                _call, max_retries=self.max_retries
            )
            self.circuit.record_success()
        except Exception as exc:
            classified = _classify_llm_error(exc)
            self.circuit.record_failure(permanent=isinstance(classified, LLMPermanentError))
            raise classified from exc

        content = ""
        for block in response.content:
            if hasattr(block, "text"):
                content += block.text

        usage = response.usage
        uncached = _token_count(usage, "input_tokens")
        cache_write = _token_count(usage, "cache_creation_input_tokens")
        cache_read = _token_count(usage, "cache_read_input_tokens")
        completion_tokens = _token_count(usage, "output_tokens")
        # input_tokens is only the uncached part; the whole prompt is the sum.
        prompt_tokens = uncached + cache_write + cache_read

        return LLMResponse(
            content=content,
            model=response.model,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
                "cache_read_tokens": cache_read,
                "cache_write_tokens": cache_write,
            },
            finish_reason=response.stop_reason,
            raw_response=response,
            cost_usd=estimate_cost(self.model, uncached, completion_tokens, cache_read, cache_write),
            price_known=is_priced(self.model),
            latency_ms=(time.monotonic() - t0) * 1000,
        )

    def generate_stream(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> Iterator[StreamChunk]:
        if self.circuit.is_open:
            raise LLMCircuitOpenError(
                f"Anthropic circuit breaker is open for {self.model}"
            )

        import anthropic

        client = anthropic.Anthropic(api_key=self.api_key)

        system_msg = None
        conv_messages = []
        for msg in messages:
            if msg.role == "system":
                system_msg = msg.content
            else:
                conv_messages.append({"role": msg.role, "content": msg.content})
        if not conv_messages:
            conv_messages = [{"role": "user", "content": ""}]

        create_kwargs = self._request_kwargs(conv_messages, max_tokens)
        if system_msg:
            create_kwargs["system"] = self._system_param(system_msg)

        try:
            with client.messages.stream(**create_kwargs) as stream:
                self.circuit.record_success()
                for text in stream.text_stream:
                    yield StreamChunk(content=text, model=self.model)
        except Exception as exc:
            classified = _classify_llm_error(exc)
            self.circuit.record_failure(permanent=isinstance(classified, LLMPermanentError))
            raise classified from exc


# ---------------------------------------------------------------------------
# Google Gemini provider
# ---------------------------------------------------------------------------


class GeminiProvider(LLMProviderBase):
    """Google Gemini API provider."""

    def __init__(self, model: str, api_key: Optional[str] = None, **kwargs):
        super().__init__(model, **kwargs)
        self.api_key = api_key or os.getenv("GOOGLE_API_KEY")

    def validate_config(self, live: bool = False) -> bool:
        if not self.api_key or not str(self.api_key).strip():
            return False
        if not live:
            return True
        try:
            import httpx

            base = (
                self.config.get("api_base") or "https://generativelanguage.googleapis.com"
            ).rstrip("/")
            resp = httpx.get(
                f"{base}/v1beta/models",
                headers={"x-goog-api-key": self.api_key},
                timeout=5.0,
            )
            return resp.status_code == 200
        except Exception as exc:
            logger.debug("Gemini live validation failed: %s", redact_secrets(str(exc), (self.api_key,)))
            return False

    def worst_case_cost(self, messages: List[LLMMessage], max_tokens: Optional[int]) -> float:
        return worst_case_cost(self.model, estimate_prompt_tokens(messages),
                               max_tokens or GUARD_DEFAULT_OUTPUT_TOKENS)

    def generate(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        if self.circuit.is_open:
            raise LLMCircuitOpenError(
                f"Gemini circuit breaker is open for {self.model}"
            )

        t0 = time.monotonic()

        def _call():
            from google import genai

            client = genai.Client(api_key=self.api_key)

            # Build contents from messages
            system_instruction = None
            contents = []
            for msg in messages:
                if msg.role == "system":
                    system_instruction = msg.content
                else:
                    role = "model" if msg.role == "assistant" else "user"
                    contents.append({"role": role, "parts": [{"text": msg.content}]})

            if not contents:
                contents = [{"role": "user", "parts": [{"text": ""}]}]

            config: Dict[str, Any] = {"temperature": temperature}
            if max_tokens:
                config["max_output_tokens"] = max_tokens

            generate_kwargs: Dict[str, Any] = {
                "model": self.model,
                "contents": contents,
                "config": config,
            }
            if system_instruction:
                generate_kwargs["config"]["system_instruction"] = system_instruction

            return client.models.generate_content(**generate_kwargs)

        try:
            response = _retry_with_backoff(
                _call, max_retries=self.max_retries
            )
            self.circuit.record_success()
        except Exception as exc:
            classified = _classify_llm_error(exc)
            self.circuit.record_failure(permanent=isinstance(classified, LLMPermanentError))
            raise classified from exc

        content = response.text or ""
        usage_meta = getattr(response, "usage_metadata", None)
        prompt_tokens = getattr(usage_meta, "prompt_token_count", 0) if usage_meta else 0
        completion_tokens = (
            getattr(usage_meta, "candidates_token_count", 0) if usage_meta else 0
        )

        return LLMResponse(
            content=content,
            model=self.model,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            }
            if usage_meta
            else None,
            finish_reason="stop",
            raw_response=response,
            cost_usd=estimate_cost(self.model, prompt_tokens, completion_tokens),
            price_known=is_priced(self.model),
            latency_ms=(time.monotonic() - t0) * 1000,
        )


# ---------------------------------------------------------------------------
# Fake provider (tests and offline development)
# ---------------------------------------------------------------------------


class FakeProvider(LLMProviderBase):
    """Offline provider that never touches the network.

    Select it with ``LLMAbstraction(provider="fake")`` or by setting
    ``LLMFED_LLM_PROVIDER=fake`` before the first :func:`get_llm` call. It is
    never picked by ``provider="auto"``, so it cannot stand in for a real
    provider by accident.

    Replies are deterministic: queued replies (see :meth:`queue`) are returned
    first, in order; after that each reply is derived from the last message,
    so the same prompt always gets the same text. Every call is recorded in
    :attr:`calls` so tests can assert on prompts. ``fake_cost_usd`` (or the
    ``LLMFED_FAKE_COST_USD`` env var) sets a per-call cost so budget and
    spend tracking can be exercised without spending anything.
    """

    def __init__(self, model: str = "fake", **kwargs):
        super().__init__(model, **kwargs)
        self.calls: List[List[LLMMessage]] = []
        self._replies: List[str] = list(kwargs.get("replies") or [])
        self.cost_per_call = float(
            kwargs.get("fake_cost_usd", os.getenv("LLMFED_FAKE_COST_USD", "0"))
        )
        self.fail_with: Optional[Exception] = None
        # Tests flip this to act like a paid model the price table can't price.
        self.price_known: bool = True

    def validate_config(self, live: bool = False) -> bool:
        return True

    def worst_case_cost(self, messages: List[LLMMessage], max_tokens: Optional[int]) -> float:
        return self.cost_per_call

    def queue(self, *replies: str) -> None:
        """Queue replies to return, in order, before the derived ones."""
        self._replies.extend(replies)

    def generate(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        self.calls.append(list(messages))
        if self.fail_with is not None:
            raise self.fail_with
        if self._replies:
            content = self._replies.pop(0)
        else:
            import hashlib

            last = messages[-1].content if messages else ""
            digest = hashlib.sha1(last.encode("utf-8")).hexdigest()[:8]
            content = f"Fake reply {digest}: the crowd is on its feet tonight."
        prompt_tokens = sum(len(m.content.split()) for m in messages)
        completion_tokens = len(content.split())
        return LLMResponse(
            content=content,
            model=self.model,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
            finish_reason="stop",
            cost_usd=self.cost_per_call,
            price_known=self.price_known,
        )


# ---------------------------------------------------------------------------
# Provider registry
# ---------------------------------------------------------------------------

_PROVIDER_REGISTRY: Dict[str, type] = {
    "openai": OpenAIProvider,
    "ollama": OllamaProvider,
    "anthropic": AnthropicProvider,
    "gemini": GeminiProvider,
    "fake": FakeProvider,
}


# ---------------------------------------------------------------------------
# Token budget tracker
# ---------------------------------------------------------------------------


class BudgetExceededError(LLMError):
    """Raised when the LLM budget hard limit has been reached."""


@dataclass
class TokenBudget:
    """Track cumulative token usage across requests with optional caps.

    Call :meth:`reset` periodically (e.g. at the start of each game day)
    to prevent unbounded accumulation in long-running processes.

    Budget limits (set via env vars or constructor):
        * ``LLMFED_BUDGET_SOFT_USD`` — log a warning, switch to shorter max_tokens
        * ``LLMFED_BUDGET_HARD_USD`` — raise :class:`BudgetExceededError`
    """

    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_cost_usd: float = 0.0
    request_count: int = 0
    # Lifetime counters survive resets — useful for billing/monitoring
    lifetime_prompt_tokens: int = 0
    lifetime_completion_tokens: int = 0
    lifetime_cost_usd: float = 0.0
    lifetime_request_count: int = 0

    # Configurable budget caps (0 = unlimited)
    soft_limit_usd: float = 0.0
    hard_limit_usd: float = 0.0
    _soft_warned: bool = field(default=False, repr=False)

    def __post_init__(self):
        # Allow env-var overrides
        if self.soft_limit_usd == 0:
            self.soft_limit_usd = float(os.getenv("LLMFED_BUDGET_SOFT_USD", "0"))
        if self.hard_limit_usd == 0:
            self.hard_limit_usd = float(os.getenv("LLMFED_BUDGET_HARD_USD", "0"))

    def check_budget(self, next_call_usd: float = 0.0) -> None:
        """Raise if the hard limit is reached, or if a call that could cost
        ``next_call_usd`` would pass it; warn on soft limit."""
        if self.hard_limit_usd > 0 and self.lifetime_cost_usd >= self.hard_limit_usd:
            raise BudgetExceededError(
                f"LLM budget hard limit reached: ${self.lifetime_cost_usd:.4f} >= ${self.hard_limit_usd:.4f}"
            )
        if self.hard_limit_usd > 0 and self.lifetime_cost_usd + next_call_usd > self.hard_limit_usd:
            raise BudgetExceededError(
                f"LLM call could cost up to ${next_call_usd:.4f}, which would pass the hard limit "
                f"(${self.lifetime_cost_usd:.4f} of ${self.hard_limit_usd:.4f} spent)"
            )
        if self.soft_limit_usd > 0 and self.lifetime_cost_usd >= self.soft_limit_usd and not self._soft_warned:
            self._soft_warned = True
            logger.warning(
                "LLM budget soft limit reached: $%.4f >= $%.4f — consider reducing max_tokens",
                self.lifetime_cost_usd, self.soft_limit_usd,
            )

    def record(self, response: LLMResponse) -> None:
        self.request_count += 1
        self.lifetime_request_count += 1
        self.total_cost_usd += response.cost_usd
        self.lifetime_cost_usd += response.cost_usd
        if response.usage:
            prompt = response.usage.get("prompt_tokens", 0)
            completion = response.usage.get("completion_tokens", 0)
            self.total_prompt_tokens += prompt
            self.total_completion_tokens += completion
            self.lifetime_prompt_tokens += prompt
            self.lifetime_completion_tokens += completion
        # Drop heavy raw_response to prevent memory growth
        response.raw_response = None
        _notify_usage(response)

    def reset(self) -> Dict[str, Any]:
        """Reset window counters and return the snapshot before reset."""
        snapshot = self.summary()
        self.total_prompt_tokens = 0
        self.total_completion_tokens = 0
        self.total_cost_usd = 0.0
        self.request_count = 0
        self._soft_warned = False
        return snapshot

    @property
    def total_tokens(self) -> int:
        return self.total_prompt_tokens + self.total_completion_tokens

    @property
    def is_over_soft_limit(self) -> bool:
        return self.soft_limit_usd > 0 and self.lifetime_cost_usd >= self.soft_limit_usd

    def summary(self) -> Dict[str, Any]:
        return {
            "request_count": self.request_count,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_completion_tokens": self.total_completion_tokens,
            "total_tokens": self.total_tokens,
            "total_cost_usd": round(self.total_cost_usd, 6),
            "lifetime_request_count": self.lifetime_request_count,
            "lifetime_cost_usd": round(self.lifetime_cost_usd, 6),
            "soft_limit_usd": self.soft_limit_usd,
            "hard_limit_usd": self.hard_limit_usd,
            "is_over_soft_limit": self.is_over_soft_limit,
        }


# ---------------------------------------------------------------------------
# Usage listeners
# ---------------------------------------------------------------------------

_usage_listeners: List[Any] = []


def add_usage_listener(listener) -> None:
    """Call ``listener(response)`` after every recorded LLM response.

    Used by per-world spend tracking. Listeners must not raise; any error is
    logged and ignored so bookkeeping can never break a generation.
    """
    if listener not in _usage_listeners:
        _usage_listeners.append(listener)


def remove_usage_listener(listener) -> None:
    if listener in _usage_listeners:
        _usage_listeners.remove(listener)


def _notify_usage(response: "LLMResponse") -> None:
    for listener in list(_usage_listeners):
        try:
            listener(response)
        except Exception as exc:  # pragma: no cover - defensive
            logger.warning("LLM usage listener failed: %s", exc)


# ---------------------------------------------------------------------------
# Spend guards
# ---------------------------------------------------------------------------

_spend_guards: List[Any] = []


def add_spend_guard(guard) -> None:
    """Call ``guard(worst_case_usd)`` before every LLM call.

    The guard raises :class:`BudgetExceededError` to refuse a call that could
    take spending past a cap. Used by per-world budgets, so the last call of
    the day can't run past the daily cap.
    """
    if guard not in _spend_guards:
        _spend_guards.append(guard)


def remove_spend_guard(guard) -> None:
    if guard in _spend_guards:
        _spend_guards.remove(guard)


def _check_spend_guards(worst_case_usd: float) -> None:
    for guard in list(_spend_guards):
        guard(worst_case_usd)


# ---------------------------------------------------------------------------
# Main abstraction
# ---------------------------------------------------------------------------


class LLMAbstraction:
    """
    Main LLM abstraction interface.

    Automatically selects and manages LLM providers with fallback support.
    """

    def __init__(
        self,
        provider: str = "auto",
        model: Optional[str] = None,
        fallback_providers: Optional[List[str]] = None,
        **kwargs,
    ):
        self.provider_name = provider
        # An explicit model wins for every provider; otherwise each provider
        # reads its own setting (OPENAI_MODEL, ANTHROPIC_MODEL, GEMINI_MODEL,
        # OLLAMA_MODEL), see llm_abstraction.pricing.MODEL_SETTINGS.
        self._model_override = model
        default_fallbacks = ["ollama", "openai", "anthropic", "gemini"]
        self.fallback_providers = fallback_providers or default_fallbacks
        self.model = model or default_model(
            provider if provider != "auto" else self.fallback_providers[0]
        )
        self.config = kwargs
        self.budget = TokenBudget()
        self._provider_instance = None
        self._provider_lock = threading.Lock()
        from core_engine.dispatcher import LLMDispatcher
        self._dispatcher = LLMDispatcher()

    @property
    def provider(self) -> LLMProviderBase:
        if getattr(self, "_provider_instance", None) is None:
            with getattr(self, "_provider_lock", threading.Lock()):
                if getattr(self, "_provider_instance", None) is None:
                    try:
                        self._provider_instance = self._initialize_provider()
                    except Exception as e:
                        raise LLMPermanentError(f"Failed to initialize provider: {e}") from e
        return self._provider_instance

    @provider.setter
    def provider(self, value: LLMProviderBase) -> None:
        self._provider_instance = value

    def _initialize_provider(self) -> LLMProviderBase:
        if self.provider_name == "auto":
            for provider_name in self.fallback_providers:
                try:
                    provider = self._create_provider(provider_name)
                    if provider.validate_config():
                        logger.info("Using LLM provider: %s", provider_name)
                        return provider
                except Exception as e:
                    logger.warning("Failed to initialize %s: %s", provider_name, e)

            raise RuntimeError("No LLM provider could be initialized")

        provider = self._create_provider(self.provider_name)
        if not provider.validate_config():
            raise RuntimeError(
                f"Provider {self.provider_name} configuration invalid"
            )
        return provider

    def _create_provider(self, provider_name: str) -> LLMProviderBase:
        cls = _PROVIDER_REGISTRY.get(provider_name)
        if cls is None:
            raise ValueError(
                f"Unknown provider: {provider_name}. "
                f"Available: {list(_PROVIDER_REGISTRY.keys())}"
            )
        model = getattr(self, "_model_override", None) or default_model(provider_name)
        instance = cls(model, **self.config)
        self.model = instance.model
        return instance

    def _worst_case(self, messages: List[LLMMessage], max_tokens: Optional[int]) -> float:
        """The most this call could cost. A provider plugged in from outside may not
        say, so price it by its model (or this client's) at the dearest rates."""
        method = getattr(self.provider, "worst_case_cost", None)
        if callable(method):
            return method(messages, max_tokens)
        model = getattr(self.provider, "model", None) or self.model or ""
        return worst_case_cost(model, estimate_prompt_tokens(messages), max_tokens or 1024)

    def _check_spend(self, messages: List[LLMMessage], max_tokens: Optional[int]) -> None:
        """Refuse a call that could pass the hard limit or a world's daily cap."""
        worst = self._worst_case(messages, max_tokens)
        self.budget.check_budget(worst)
        _check_spend_guards(worst)

    def _effective_max_tokens(self, max_tokens: Optional[int]) -> Optional[int]:
        """Reduce max_tokens when over the soft budget limit."""
        if self.budget.is_over_soft_limit and (max_tokens is None or max_tokens > 100):
            return 100  # conserve tokens while still producing useful output
        return max_tokens

    def generate(
        self,
        prompt: str,
        system_message: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        messages = []
        if system_message:
            messages.append(LLMMessage(role="system", content=system_message))
        messages.append(LLMMessage(role="user", content=prompt))

        max_tokens = self._effective_max_tokens(max_tokens)
        self._check_spend(messages, max_tokens)
        response = self.provider.generate(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        self.budget.record(response)
        return response

    def generate_with_messages(
        self,
        messages: List[LLMMessage],
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> LLMResponse:
        max_tokens = self._effective_max_tokens(max_tokens)
        self._check_spend(messages, max_tokens)
        response = self.provider.generate(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )
        self.budget.record(response)
        return response

    def stream(
        self,
        prompt: str,
        system_message: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        **kwargs,
    ) -> Iterator[StreamChunk]:
        """Stream tokens from the LLM provider."""
        messages = []
        if system_message:
            messages.append(LLMMessage(role="system", content=system_message))
        messages.append(LLMMessage(role="user", content=prompt))
        self._check_spend(messages, max_tokens)
        return self.provider.generate_stream(
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            **kwargs,
        )

    def get_budget_summary(self) -> Dict[str, Any]:
        return self.budget.summary()

    async def generate_action_async(self, prompt: dict) -> dict:
        """Takes a structured dict prompt, sends it to the LLM, and parses
        the JSON response. Transient errors fall back to a stub action;
        LLMPermanentError propagates to the caller."""
        if not isinstance(prompt, dict) or not prompt:
            logger.error("generate_action_async called with empty or non-dict prompt")
            return self._fallback_stub()

        self.budget.check_budget()
        messages = [LLMMessage(role="user", content=json.dumps(prompt))]

        try:
            # A daily cap the call could pass refuses it here; the stub stands in.
            _check_spend_guards(self._worst_case(messages, None))
            response = await self.provider.generate_async(messages=messages, temperature=0.7)
            self.budget.record(response)
            return self._parse_response(response.content)
        except LLMPermanentError:
            raise
        except BudgetExceededError as e:
            logger.info("LLM call skipped (daily budget), using fallback: %s", e)
            return self._fallback_stub()
        except Exception as e:
            logger.warning("LLM call failed (transient), using fallback: %s", e)
            return self._fallback_stub()

    def _parse_response(self, content: str) -> dict:
        try:
            parsed = json.loads(content)
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, TypeError) as e:
            logger.debug("LLM returned non-JSON content: %s", e)
        return self._fallback_stub()

    def _fallback_stub(self) -> dict:
        fallback = self._dispatcher.choose_action()
        return {
            "action_id": fallback.action_id,
            "description": fallback.description,
            "meta": fallback.meta,
        }


# ---------------------------------------------------------------------------
# World-scoped provider resolver (thread-safe, keyed by world + provider + model)
# ---------------------------------------------------------------------------

_default_llm: Optional[LLMAbstraction] = None
_llm_cache: Dict[Tuple[Optional[str], str, Optional[str], str], LLMAbstraction] = {}
_llm_cache_lock = threading.Lock()

# Bound per-request / per-world-scope by game_service.llm_policy.world_scope.
_world_llm_binding: contextvars.ContextVar[Optional[Dict[str, Any]]] = contextvars.ContextVar(
    "llmfed_world_llm_binding", default=None
)


@contextmanager
def world_llm_context(
    world_id: Optional[str],
    provider: Optional[str] = None,
    model: Optional[str] = None,
    **kwargs: Any,
) -> Iterator[None]:
    """Bind a world's resolved provider config for all :func:`get_llm` calls in this scope."""
    binding: Dict[str, Any] = {
        "world_id": world_id,
        "provider": provider,
        "model": model,
        "kwargs": kwargs,
    }
    token = _world_llm_binding.set(binding)
    try:
        yield
    finally:
        _world_llm_binding.reset(token)


def get_llm(
    world_id: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    **kwargs: Any,
) -> LLMAbstraction:
    """Resolve an :class:`LLMAbstraction` instance for a world, provider, and model.

    When called with no overrides inside :func:`world_llm_context`, automatically
    uses the active world's bound provider, model, and credentials. Falls back to
    the server default (``LLMFED_LLM_PROVIDER`` or ``auto``) when no world
    override exists.

    Instances are cached by ``(world_id, provider, model, config_fingerprint)`` so
    concurrent worlds using different BYOK keys or managed tiers never leak across
    world boundaries.
    """
    binding = _world_llm_binding.get()
    if world_id is None and provider is None and model is None and not kwargs:
        if binding:
            world_id = binding.get("world_id")
            provider = binding.get("provider")
            model = binding.get("model")
            kwargs = dict(binding.get("kwargs") or {})
        elif _default_llm is not None:
            return _default_llm

    effective_provider = (
        provider or os.getenv("LLMFED_LLM_PROVIDER", "auto") or "auto"
    ).strip().lower()
    effective_model = model.strip() if isinstance(model, str) and model.strip() else None
    config_fp = (
        f"{fingerprint_secret(kwargs.get('api_key'))}:"
        f"{kwargs.get('api_base') or ''}"
    )
    cache_key = (world_id, effective_provider, effective_model, config_fp)

    cached = _llm_cache.get(cache_key)
    if cached is not None:
        return cached

    with _llm_cache_lock:
        cached = _llm_cache.get(cache_key)
        if cached is None:
            cached = LLMAbstraction(
                provider=effective_provider,
                model=effective_model,
                **kwargs,
            )
            _llm_cache[cache_key] = cached
        return cached


def invalidate_world_llm(world_id: str) -> None:
    """Evict all cached LLM instances for ``world_id`` (call after provider/key updates)."""
    with _llm_cache_lock:
        for key in [k for k in _llm_cache if k[0] == world_id]:
            _llm_cache.pop(key, None)


def reset_llm() -> None:
    """Reset all cached LLM instances (useful for testing)."""
    with _llm_cache_lock:
        _llm_cache.clear()
