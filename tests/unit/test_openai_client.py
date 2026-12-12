"""Wire mapping of the OpenAI-compatible client, without network calls."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest
from openai import AsyncOpenAI

from darijadesk.adapters.llm.openai_client import OpenAILLMClient
from darijadesk.domain.llm import ChatMessage, ToolCall


class _StubClient:
    def __init__(self, completion: Any) -> None:
        self.completion = completion
        self.kwargs: dict[str, Any] | None = None
        self.chat = SimpleNamespace(completions=self)

    async def create(self, **kwargs: Any) -> Any:
        self.kwargs = kwargs
        return self.completion


def _client(stub: _StubClient) -> OpenAILLMClient:
    return OpenAILLMClient(
        base_url="http://localhost",
        api_key="test-key",
        model="llama-test",
        client=cast(AsyncOpenAI, stub),
    )


@pytest.mark.unit
async def test_tool_call_response_is_normalized() -> None:
    completion = SimpleNamespace(
        model="llama-test-2026",
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(
                    content=None,
                    tool_calls=[
                        SimpleNamespace(
                            id="call-9",
                            function=SimpleNamespace(
                                name="search_products", arguments='{"query": "lampe"}'
                            ),
                        )
                    ],
                ),
                finish_reason="tool_calls",
            )
        ],
        usage=SimpleNamespace(prompt_tokens=12, completion_tokens=4),
    )
    stub = _StubClient(completion)
    response = await _client(stub).complete(
        [ChatMessage(role="user", content="lampe")],
        [{"type": "function", "function": {"name": "search_products"}}],
    )
    assert response.message.tool_calls[0].name == "search_products"
    assert response.usage.total == 16
    assert stub.kwargs is not None
    assert stub.kwargs["tool_choice"] == "auto"
    assert stub.kwargs["max_tokens"] == 400


@pytest.mark.unit
async def test_plain_answer_without_tools_omits_tool_fields() -> None:
    completion = SimpleNamespace(
        model=None,
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content="Salam!", tool_calls=None),
                finish_reason="stop",
            )
        ],
        usage=None,
    )
    stub = _StubClient(completion)
    response = await _client(stub).complete([ChatMessage(role="user", content="salam")], [])
    assert response.message.content == "Salam!"
    assert response.model == "llama-test"
    assert stub.kwargs is not None
    assert "tools" not in stub.kwargs


@pytest.mark.unit
def test_tool_messages_carry_the_call_id() -> None:
    from darijadesk.adapters.llm.openai_client import _to_wire

    assistant = ChatMessage(
        role="assistant",
        tool_calls=(ToolCall(id="call-1", name="search_products", arguments="{}"),),
    )
    wire_assistant = _to_wire(assistant)
    assert wire_assistant["tool_calls"] is not None  # type: ignore[index]
    wire_tool = _to_wire(ChatMessage(role="tool", content="ok", tool_call_id="call-1"))
    assert wire_tool == {"role": "tool", "tool_call_id": "call-1", "content": "ok"}


@pytest.mark.unit
def test_the_sdk_keeps_no_retry_loop_of_its_own() -> None:
    client = OpenAILLMClient(base_url="http://localhost", api_key="test-key", model="llama-test")
    assert client._client.max_retries == 0
