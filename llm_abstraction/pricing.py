"""Token prices for the paid LLM providers, and the per-provider model setting.

Prices are USD per **1M** tokens at each provider's standard (pay-as-you-go)
tier, for prompts under the long-context threshold. Sources, checked on
``PRICES_CHECKED``:

* Anthropic: the Claude API pricing table (first-party rates).
* OpenAI: developers.openai.com/api/docs/pricing (standard tier). The three
  legacy models at the end are no longer listed there and keep their last
  published price.
* Google: the Vertex AI generative AI pricing page (global endpoint). Where a
  model's price rises on a published date in early 2027 the higher price is
  used, so the table stays on the safe side.

Anthropic prompt caching: a cached prompt prefix is billed at the cache
write rate the first time (1.25x the input price for the 5-minute cache) and
at the cache read rate after that (about 0.1x the input price; the table sets
the read price where Anthropic publishes a different one).

A model that is not in the table is charged at :data:`UNKNOWN_MODEL_PRICE`,
the highest rate in the table, and the response is marked ``price_known=False``
so the spend meter can say so. That keeps a world's daily budget binding even
when someone points the game at a model nobody has priced yet.
Ollama and the fake provider run locally and always cost $0.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

PRICES_CHECKED = "2026-12-11"


# Prompt caching multipliers on the input price (5-minute cache).
CACHE_WRITE_MULTIPLIER = 1.25
CACHE_READ_MULTIPLIER = 0.1


@dataclass(frozen=True)
class Price:
    input_per_m: float
    output_per_m: float
    # Set where the provider publishes a cache read price other than 0.1x input.
    cache_read_per_m: Optional[float] = None

    @property
    def cache_write_rate(self) -> float:
        return self.input_per_m * CACHE_WRITE_MULTIPLIER

    @property
    def cache_read_rate(self) -> float:
        if self.cache_read_per_m is not None:
            return self.cache_read_per_m
        return self.input_per_m * CACHE_READ_MULTIPLIER

    def cost(self, prompt_tokens: int, completion_tokens: int,
             cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
        """USD for one request. ``prompt_tokens`` is the uncached input only;
        cached input is passed as ``cache_read_tokens`` / ``cache_write_tokens``."""
        return (
            prompt_tokens * self.input_per_m
            + completion_tokens * self.output_per_m
            + cache_read_tokens * self.cache_read_rate
            + cache_write_tokens * self.cache_write_rate
        ) / 1_000_000


PRICES: Dict[str, Price] = {
    # --- Anthropic -------------------------------------------------------
    "claude-fable-5-2": Price(8.00, 40.00, cache_read_per_m=0.20),
    "claude-mythos-5-2": Price(8.00, 40.00, cache_read_per_m=0.20),
    "claude-fable-5-1": Price(10.00, 50.00, cache_read_per_m=0.25),
    "claude-mythos-5-1": Price(10.00, 50.00, cache_read_per_m=0.25),
    "claude-fable-5": Price(10.00, 50.00),
    "claude-opus-5-5": Price(4.00, 20.00, cache_read_per_m=0.20),
    "claude-opus-5": Price(5.00, 25.00),
    "claude-opus-4-8": Price(5.00, 25.00),
    "claude-opus-4-7": Price(5.00, 25.00),
    "claude-opus-4-6": Price(5.00, 25.00),
    "claude-sonnet-5-5": Price(2.00, 10.00, cache_read_per_m=0.10),
    "claude-sonnet-5": Price(2.00, 10.00),
    "claude-sonnet-4-6": Price(3.00, 15.00),
    "claude-haiku-5-5": Price(0.10, 0.50),
    "claude-haiku-4-5": Price(1.00, 5.00),
    # older Claude 4 releases: last price this repo had for them
    "claude-opus-4": Price(15.00, 75.00),
    "claude-sonnet-4": Price(3.00, 15.00),
    # --- OpenAI ----------------------------------------------------------
    "gpt-6.2-astra": Price(8.00, 40.00),
    "gpt-6.2-sol": Price(2.00, 10.00),
    "gpt-6-astra": Price(10.00, 50.00),
    "gpt-6.1-sol": Price(2.00, 10.00),
    "gpt-6.1-terra": Price(1.00, 5.00),
    "gpt-6-sol": Price(2.00, 10.00),
    "gpt-6-luna": Price(0.10, 0.50),
    "gpt-5.6-sol": Price(5.00, 30.00),
    "gpt-5.6-terra": Price(2.00, 12.00),
    "gpt-5.6-luna": Price(0.20, 1.20),
    "gpt-5.5": Price(5.00, 30.00),
    "gpt-5.5-pro": Price(30.00, 180.00),
    "gpt-5.4": Price(2.50, 15.00),
    "gpt-5.4-pro": Price(30.00, 180.00),
    "gpt-5.4-mini": Price(0.75, 4.50),
    "gpt-5.4-nano": Price(0.20, 1.25),
    "gpt-5.2": Price(1.75, 14.00),
    "gpt-5.2-pro": Price(21.00, 168.00),
    "gpt-5.1": Price(1.25, 10.00),
    "gpt-5": Price(1.25, 10.00),
    "gpt-5-mini": Price(0.25, 2.00),
    "gpt-5-nano": Price(0.05, 0.40),
    "gpt-5-pro": Price(15.00, 120.00),
    "gpt-4.1": Price(2.00, 8.00),
    "gpt-4.1-mini": Price(0.40, 1.60),
    "gpt-4o": Price(2.50, 10.00),
    "gpt-4o-mini": Price(0.15, 0.60),
    "o3": Price(2.00, 8.00),
    "o3-pro": Price(20.00, 80.00),
    # legacy, no longer on OpenAI's price page: last published price
    "gpt-4-turbo": Price(10.00, 30.00),
    "gpt-4": Price(30.00, 60.00),
    "gpt-3.5-turbo": Price(0.50, 1.50),
    # --- Google Gemini ---------------------------------------------------
    "gemini-3.8-flash": Price(1.50, 7.50),
    "gemini-3.7-flash": Price(1.50, 7.50),
    "gemini-3.6-flash": Price(1.50, 7.50),
    "gemini-3.5-flash": Price(1.50, 9.00),
    "gemini-3.5-flash-lite": Price(0.30, 2.50),
    "gemini-3.1-pro-preview": Price(2.00, 12.00),
    "gemini-3.1-flash-lite": Price(0.25, 1.50),
    "gemini-2.5-pro": Price(1.25, 10.00),
    "gemini-2.5-flash": Price(0.30, 2.50),
    "gemini-2.5-flash-lite": Price(0.10, 0.40),
    "gemini-2.0-flash": Price(0.15, 0.60),
    "gemini-2.0-flash-lite": Price(0.075, 0.30),
}

# Charged for any paid-provider model the table doesn't know: the highest
# input and output rate in the table, so an unpriced model can't run free.
UNKNOWN_MODEL_PRICE = Price(
    max(p.input_per_m for p in PRICES.values()),
    max(p.output_per_m for p in PRICES.values()),
)

# A model id may carry a dated snapshot or a "latest" tag after the base name
# (claude-sonnet-4-20250514, gpt-4o-2024-08-06, claude-opus-4-5@20251101,
# gemini-2.5-flash-latest). Nothing else may follow: "gpt-4.1-mini" is its own
# model and must never be priced as "gpt-4".
_SUFFIX = re.compile(r"(?:[-@](?:\d{8}|\d{4}-\d{2}-\d{2}|latest|\d{3}))?")
# Hosted names that put a vendor in front ("anthropic.claude-opus-5-5",
# "models/gemini-2.5-flash", "openai/gpt-4o").
_PREFIX = re.compile(r"^(?:[a-z]{2,6}\.)?(?:anthropic|models|openai|google)[./]")


def _normalise(model: str) -> str:
    name = (model or "").strip().lower()
    return _PREFIX.sub("", name)


def matched_key(model: str) -> Optional[str]:
    """The table entry ``model`` is priced as, or None."""
    name = _normalise(model)
    if name in PRICES:
        return name
    # Longest key first so "gpt-4o-mini-2024-07-18" finds gpt-4o-mini.
    for key in sorted(PRICES, key=len, reverse=True):
        if name.startswith(key) and _SUFFIX.fullmatch(name[len(key):]):
            return key
    return None


def lookup(model: str) -> Optional[Price]:
    """The table price for ``model``, or None if the table can't price it."""
    key = matched_key(model)
    return PRICES[key] if key else None


def is_priced(model: str) -> bool:
    return lookup(model) is not None


def price_for(model: str) -> Tuple[Price, bool]:
    """``(price, known)``; unknown models get :data:`UNKNOWN_MODEL_PRICE`."""
    price = lookup(model)
    if price is None:
        return UNKNOWN_MODEL_PRICE, False
    return price, True


def estimate_cost(model: str, prompt_tokens: int, completion_tokens: int,
                  cache_read_tokens: int = 0, cache_write_tokens: int = 0) -> float:
    """USD cost of one request to a paid provider."""
    price, _ = price_for(model)
    return price.cost(prompt_tokens or 0, completion_tokens or 0,
                      cache_read_tokens or 0, cache_write_tokens or 0)


def worst_case_cost(model: str, prompt_tokens: int, max_output_tokens: int) -> float:
    """The most one request can cost before it is sent: every prompt token at
    the cache write rate (the dearest input rate) and every allowed output
    token used. Used to refuse a call that could take a world past its cap."""
    price, _ = price_for(model)
    return price.cost(0, max_output_tokens or 0, cache_write_tokens=prompt_tokens or 0)


# ---------------------------------------------------------------------------
# Model per provider
# ---------------------------------------------------------------------------

# (env vars to read in order, default). OPENAI_MODEL used to pick the model
# for every provider, and the sample .env sets it for Ollama, so Ollama still
# falls back to it.
MODEL_SETTINGS: Dict[str, Tuple[Tuple[str, ...], str]] = {
    "openai": (("OPENAI_MODEL",), "gpt-3.5-turbo"),
    "anthropic": (("ANTHROPIC_MODEL",), "claude-haiku-5-5"),
    "gemini": (("GEMINI_MODEL",), "gemini-2.5-flash"),
    "ollama": (("OLLAMA_MODEL", "OPENAI_MODEL"), "llama3"),
    "fake": (("LLMFED_FAKE_MODEL",), "fake"),
}

# Providers that cost nothing to call.
FREE_PROVIDERS = frozenset({"ollama", "fake"})


def default_model(provider: str) -> str:
    """The model a provider uses when none is passed in."""
    env_names, fallback = MODEL_SETTINGS.get(provider, (("OPENAI_MODEL",), "gpt-3.5-turbo"))
    for name in env_names:
        value = (os.getenv(name) or "").strip()
        if value:
            return value
    return fallback


def is_local_endpoint(url: Optional[str]) -> bool:
    """True for an OpenAI-compatible server on this machine or the local
    network (Ollama's /v1, LM Studio, vLLM...), which costs nothing to call."""
    if not url:
        return False
    import ipaddress
    from urllib.parse import urlparse

    host = (urlparse(url).hostname or "").lower()
    if host in ("localhost", "ollama") or host.endswith(".local") or host.endswith(".localhost"):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_loopback or ip.is_private
