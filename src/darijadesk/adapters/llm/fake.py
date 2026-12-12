"""Scripted LLM clients for tests."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from darijadesk.domain.errors import LLMResponseError
from darijadesk.domain.llm import ChatMessage, ChatRole, LLMResponse, TokenUsage, ToolCall


class FakeLLM:
    """Return scripted responses or raise scripted errors, recording calls."""

    def __init__(self, responses: Sequence[LLMResponse | BaseException]) -> None:
        self._responses = list(responses)
        self.calls: list[list[ChatMessage]] = []
        self.tool_schemas: list[list[Mapping[str, Any]]] = []

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 400,
    ) -> LLMResponse:
        self.calls.append(list(messages))
        self.tool_schemas.append(list(tools))
        if not self._responses:
            raise LLMResponseError("no scripted response left")
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


def text_response(content: str, *, model: str = "fake", prompt_tokens: int = 10) -> LLMResponse:
    """Build a plain assistant answer."""
    return LLMResponse(
        model=model,
        message=ChatMessage(role=ChatRole.ASSISTANT, content=content),
        usage=_usage(prompt_tokens, content),
    )


def tool_call_response(
    name: str,
    arguments: str = "{}",
    *,
    call_id: str = "call-1",
    content: str = "",
    model: str = "fake",
    prompt_tokens: int = 10,
) -> LLMResponse:
    """Build an assistant message requesting one tool."""
    return LLMResponse(
        model=model,
        message=ChatMessage(
            role=ChatRole.ASSISTANT,
            content=content,
            tool_calls=(ToolCall(id=call_id, name=name, arguments=arguments),),
        ),
        usage=_usage(prompt_tokens, arguments),
    )


def _usage(prompt_tokens: int, text: str) -> TokenUsage:
    return TokenUsage(prompt_tokens=prompt_tokens, completion_tokens=max(1, len(text) // 4))
