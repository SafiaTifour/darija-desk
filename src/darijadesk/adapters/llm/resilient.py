"""Retry, timeout, breaker and cache around any LLM client."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping, Sequence
from typing import Any

from tenacity import AsyncRetrying, RetryCallState, retry_if_exception, stop_after_attempt

from darijadesk.adapters.llm.breaker import CircuitBreaker
from darijadesk.adapters.llm.cache import ReplayCache
from darijadesk.domain.errors import (
    CircuitOpenError,
    LLMError,
    LLMRateLimitError,
    LLMServerError,
    LLMTimeoutError,
)
from darijadesk.domain.llm import ChatMessage, LLMResponse
from darijadesk.domain.ports import LLMClient

RETRYABLE = (LLMTimeoutError, LLMRateLimitError, LLMServerError)


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, RETRYABLE)


class ResilientLLM:
    """Wrap a client with cache, breaker, timeout and bounded retries."""

    def __init__(
        self,
        inner: LLMClient,
        *,
        model: str,
        cache: ReplayCache | None = None,
        breaker: CircuitBreaker | None = None,
        timeout_seconds: float = 30.0,
        max_attempts: int = 3,
        wait_initial: float = 0.5,
        wait_max: float = 4.0,
    ) -> None:
        self._inner = inner
        self._model = model
        self._cache = cache
        self._breaker = breaker
        self._timeout = timeout_seconds
        self._max_attempts = max_attempts
        self._wait_initial = wait_initial
        self._wait_max = wait_max

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 400,
    ) -> LLMResponse:
        cache = self._cache
        key = (
            cache.key(self._model, messages, tools, temperature, max_tokens)
            if cache is not None
            else None
        )
        if cache is not None and key is not None:
            cached = cache.get(key)
            if cached is not None:
                return cached
        if self._breaker is not None and not self._breaker.allow():
            raise CircuitOpenError("model provider circuit is open")
        try:
            response = await self._call_with_retries(messages, tools, temperature, max_tokens)
        except LLMError as exc:
            if self._breaker is not None and _is_retryable(exc):
                self._breaker.record_failure()
            raise
        if self._breaker is not None:
            self._breaker.record_success()
        if cache is not None and key is not None:
            cache.store(key, response)
        return response

    async def _call_with_retries(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[Mapping[str, Any]],
        temperature: float,
        max_tokens: int,
    ) -> LLMResponse:
        async def call_once() -> LLMResponse:
            try:
                return await asyncio.wait_for(
                    self._inner.complete(
                        messages, tools, temperature=temperature, max_tokens=max_tokens
                    ),
                    self._timeout,
                )
            except TimeoutError as exc:
                raise LLMTimeoutError("model call timed out") from exc

        retrying: AsyncRetrying = AsyncRetrying(
            stop=stop_after_attempt(self._max_attempts),
            wait=self._wait,
            retry=retry_if_exception(_is_retryable),
            reraise=True,
        )
        return await retrying(call_once)

    def _wait(self, state: RetryCallState) -> float:
        delay = min(self._wait_max, self._wait_initial * (2 ** (state.attempt_number - 1)))
        if state.outcome is not None:
            exc = state.outcome.exception()
            if isinstance(exc, LLMRateLimitError) and exc.retry_after is not None:
                delay = max(delay, exc.retry_after)
        return float(delay)
