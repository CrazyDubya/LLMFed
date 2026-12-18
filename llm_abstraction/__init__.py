"""
LLM Abstraction Layer

Provides a unified interface for different LLM providers with automatic fallback,
retry logic, circuit breaking, streaming, cost tracking, caching, and async support.
"""

from .provider import (
    LLMAbstraction,
    LLMMessage,
    LLMResponse,
    LLMProviderBase,
    OpenAIProvider,
    OllamaProvider,
    FakeProvider,
    StreamChunk,
    TokenBudget,
    estimate_cost,
    get_llm,
    invalidate_world_llm,
    reset_llm,
    world_llm_context,
    # Error taxonomy
    LLMError,
    LLMTransientError,
    LLMPermanentError,
    BudgetExceededError,
)
from .cache import LLMResponseCache
from .async_support import AsyncLLM

__all__ = [
    # Core
    "LLMAbstraction",
    "LLMMessage",
    "LLMResponse",
    "LLMProviderBase",
    # Providers
    "OpenAIProvider",
    "OllamaProvider",
    "FakeProvider",
    # Streaming
    "StreamChunk",
    # Errors
    "LLMError",
    "LLMTransientError",
    "LLMPermanentError",
    "BudgetExceededError",
    # Cost/budget
    "TokenBudget",
    "estimate_cost",
    # Caching
    "LLMResponseCache",
    # Async
    "AsyncLLM",
    # Singleton / world-scoped resolver
    "get_llm",
    "invalidate_world_llm",
    "reset_llm",
    "world_llm_context",
]
