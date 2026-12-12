"""Tool primitives: strict input models and a bounded, typed handler."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict

from darijadesk.domain.models import Session


class ToolInput(BaseModel):
    """Base for tool arguments: unknown fields are rejected."""

    model_config = ConfigDict(extra="forbid")


@dataclass(frozen=True)
class Tool[InputT: BaseModel]:
    """One read-only capability exposed to the model."""

    name: str
    description: str
    input_model: type[InputT]
    handler: Callable[[Session, InputT], dict[str, Any]]
    requires_verified: bool = False

    def schema(self) -> dict[str, Any]:
        """Return the OpenAI tool schema for this tool."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.input_model.model_json_schema(),
            },
        }

    async def invoke(
        self, session: Session, arguments: dict[str, Any], timeout_seconds: float
    ) -> dict[str, Any]:
        """Validate arguments and run the handler under a timeout."""
        parsed = self.input_model.model_validate(arguments)
        return await asyncio.wait_for(
            asyncio.to_thread(self.handler, session, parsed), timeout_seconds
        )
