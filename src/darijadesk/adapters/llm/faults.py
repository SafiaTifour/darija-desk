"""LLM test double that injects provider faults on a script."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from enum import StrEnum
from typing import Any

from darijadesk.domain.errors import (
    LLMRateLimitError,
    LLMResponseError,
    LLMServerError,
    LLMTimeoutError,
)
from darijadesk.domain.llm import ChatMessage, LLMResponse


class Fault(StrEnum):
    TIMEOUT = "timeout"
    RATE_LIMIT = "rate_limit"
    SERVER_ERROR = "server_error"


class FaultInjectingLLM:
    """Answer from a script where an entry may be a fault instead of a response."""

    def __init__(self, script: Sequence[LLMResponse | Fault]) -> None:
        self._script = list(script)
        self.calls = 0

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 400,
    ) -> LLMResponse:
        self.calls += 1
        if not self._script:
            raise LLMResponseError("fault script exhausted")
        item = self._script.pop(0)
        if isinstance(item, LLMResponse):
            return item
        raise _fault(item)


def _fault(fault: Fault) -> Exception:
    if fault is Fault.TIMEOUT:
        return LLMTimeoutError("provider timed out")
    if fault is Fault.RATE_LIMIT:
        return LLMRateLimitError("provider rate limited", retry_after=0.0)
    return LLMServerError("provider unavailable")
