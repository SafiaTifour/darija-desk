"""Retry, timeout, breaker and replay behaviour of ResilientLLM."""

from __future__ import annotations

from pathlib import Path

import pytest

from darijadesk.adapters.llm.breaker import BreakerState, CircuitBreaker
from darijadesk.adapters.llm.cache import ReplayCache
from darijadesk.adapters.llm.fake import text_response
from darijadesk.adapters.llm.faults import Fault, FaultInjectingLLM
from darijadesk.adapters.llm.resilient import ResilientLLM
from darijadesk.domain.errors import (
    CircuitOpenError,
    LLMResponseError,
    LLMServerError,
    LLMTimeoutError,
)
from darijadesk.domain.llm import ChatMessage
from support import FIXED_NOW, MutableClock

MESSAGES = [ChatMessage(role="user", content="salam")]


def _client(inner, clock: MutableClock | None = None, **kwargs) -> ResilientLLM:
    return ResilientLLM(
        inner,
        model="fake",
        breaker=CircuitBreaker(clock) if clock else None,
        wait_initial=0.001,
        wait_max=0.002,
        **kwargs,
    )


@pytest.mark.resilience
async def test_timeout_recovers_on_retry() -> None:
    inner = FaultInjectingLLM([Fault.TIMEOUT, Fault.TIMEOUT, text_response("salam")])
    response = await _client(inner, max_attempts=3).complete(MESSAGES, [])
    assert response.message.content == "salam"
    assert inner.calls == 3


@pytest.mark.resilience
async def test_rate_limit_is_retried() -> None:
    inner = FaultInjectingLLM([Fault.RATE_LIMIT, text_response("salam")])
    response = await _client(inner).complete(MESSAGES, [])
    assert response.message.content == "salam"
    assert inner.calls == 2


@pytest.mark.resilience
async def test_non_retryable_error_fails_after_one_call() -> None:
    inner = FaultInjectingLLM([])
    with pytest.raises(LLMResponseError):
        await _client(inner).complete(MESSAGES, [])
    assert inner.calls == 1


@pytest.mark.resilience
async def test_breaker_opens_after_five_failures_and_recovers() -> None:
    clock = MutableClock(FIXED_NOW)
    inner = FaultInjectingLLM([Fault.SERVER_ERROR] * 5 + [text_response("recovered")])
    client = _client(inner, clock, max_attempts=1)
    for _ in range(5):
        with pytest.raises(LLMServerError):
            await client.complete(MESSAGES, [])
    with pytest.raises(CircuitOpenError):
        await client.complete(MESSAGES, [])
    assert inner.calls == 5

    clock.advance(seconds=61)
    response = await client.complete(MESSAGES, [])
    assert response.message.content == "recovered"
    assert inner.calls == 6


@pytest.mark.resilience
async def test_record_then_replay_does_not_call_the_provider(tmp_path: Path) -> None:
    recorder_inner = FaultInjectingLLM([text_response("cached")])
    recorder = _client(recorder_inner, cache=ReplayCache(tmp_path, "record"))
    first = await recorder.complete(MESSAGES, [])
    replayed_inner = FaultInjectingLLM([])
    replayed = _client(replayed_inner, cache=ReplayCache(tmp_path, "replay"))
    second = await replayed.complete(MESSAGES, [])
    assert first == second
    assert replayed_inner.calls == 0


@pytest.mark.resilience
async def test_breaker_starts_closed() -> None:
    breaker = CircuitBreaker(MutableClock(FIXED_NOW))
    assert breaker.state is BreakerState.CLOSED
    assert breaker.failures == 0


@pytest.mark.resilience
async def test_timeout_is_reported_when_retries_are_exhausted() -> None:
    inner = FaultInjectingLLM([Fault.TIMEOUT] * 5)
    with pytest.raises(LLMTimeoutError):
        await _client(inner, max_attempts=2).complete(MESSAGES, [])
    assert inner.calls == 2
