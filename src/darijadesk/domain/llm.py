"""Provider-neutral models for one chat completion exchange."""

from __future__ import annotations

from enum import StrEnum

from pydantic import Field

from darijadesk.domain.models import FrozenModel


class ChatRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


class ToolCall(FrozenModel):
    """A function-call request emitted by the model."""

    id: str
    name: str
    arguments: str = "{}"


class ChatMessage(FrozenModel):
    """One message in the model conversation."""

    role: ChatRole
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = None


class TokenUsage(FrozenModel):
    prompt_tokens: int = Field(ge=0)
    completion_tokens: int = Field(ge=0)

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class LLMResponse(FrozenModel):
    """What the provider answered, normalized for the agent core."""

    model: str
    message: ChatMessage
    usage: TokenUsage
    finish_reason: str = ""
