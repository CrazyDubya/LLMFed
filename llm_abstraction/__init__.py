"""
LLM Abstraction Layer

Provides a unified interface for different LLM providers with automatic fallback,
retry logic, circuit breaking, streaming, cost tracking, and async support.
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
    reset_llm,
    # Error taxonomy
    LLMError,
    LLMTransientError,
    LLMPermanentError,
    BudgetExceededError,
)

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
    # Singleton
    "get_llm",
    "reset_llm",
]
