"""Thin OpenAI-compatible client; retries and caching live in ResilientLLM."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    RateLimitError,
)
from openai.types.chat import ChatCompletionMessageParam

from darijadesk.domain.errors import (
    LLMRateLimitError,
    LLMResponseError,
    LLMServerError,
    LLMTimeoutError,
)
from darijadesk.domain.llm import ChatMessage, ChatRole, LLMResponse, TokenUsage, ToolCall


class OpenAILLMClient:
    """Call a chat-completions endpoint and normalize the response."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        timeout_seconds: float = 30.0,
        client: AsyncOpenAI | None = None,
    ) -> None:
        self._model = model
        self._client = client or AsyncOpenAI(
            base_url=base_url,
            api_key=api_key,
            timeout=timeout_seconds,
            max_retries=0,
        )

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 400,
    ) -> LLMResponse:
        wire_messages = cast(
            "list[ChatCompletionMessageParam]",
            [_to_wire(message) for message in messages],
        )
        try:
            if tools:
                completion = await self._client.chat.completions.create(
                    model=self._model,
                    messages=wire_messages,
                    tools=cast("Any", list(tools)),
                    tool_choice="auto",
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            else:
                completion = await self._client.chat.completions.create(
                    model=self._model,
                    messages=wire_messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
        except APITimeoutError as exc:
            raise LLMTimeoutError("provider timeout") from exc
        except RateLimitError as exc:
            raise LLMRateLimitError("provider rate limited", _retry_after(exc)) from exc
        except APIConnectionError as exc:
            raise LLMServerError("provider unreachable") from exc
        except APIStatusError as exc:
            if exc.status_code >= 500:
                raise LLMServerError(f"provider status {exc.status_code}") from exc
            raise LLMResponseError(f"provider rejected the request: {exc.status_code}") from exc
        return _to_response(completion, self._model)


def _to_wire(message: ChatMessage) -> dict[str, object]:
    if message.role == "assistant" and message.tool_calls:
        return {
            "role": "assistant",
            "content": message.content or None,
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {"name": call.name, "arguments": call.arguments},
                }
                for call in message.tool_calls
            ],
        }
    if message.role == "tool":
        return {
            "role": "tool",
            "tool_call_id": message.tool_call_id or "",
            "content": message.content,
        }
    return {"role": message.role.value, "content": message.content}


def _to_response(completion: Any, fallback_model: str) -> LLMResponse:
    choice = completion.choices[0] if completion.choices else None
    if choice is None:
        raise LLMResponseError("provider returned no choices")
    message = choice.message
    tool_calls = tuple(
        ToolCall(
            id=call.id,
            name=call.function.name,
            arguments=call.function.arguments or "{}",
        )
        for call in (message.tool_calls or ())
    )
    content = message.content or ""
    usage = completion.usage
    if usage is None:
        prompt_tokens = len(content) // 4
        completion_tokens = max(1, len(content) // 4)
    else:
        prompt_tokens = int(usage.prompt_tokens)
        completion_tokens = int(usage.completion_tokens)
    return LLMResponse(
        model=str(getattr(completion, "model", None) or fallback_model),
        message=ChatMessage(role=ChatRole.ASSISTANT, content=content, tool_calls=tool_calls),
        usage=TokenUsage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens),
        finish_reason=str(getattr(choice, "finish_reason", "") or ""),
    )


def _retry_after(exc: RateLimitError) -> float | None:
    headers = getattr(exc.response, "headers", None)
    if headers is None:
        return None
    raw = headers.get("retry-after")
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None
