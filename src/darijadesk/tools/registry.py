"""Tool registry: exposure, validation and safe error conversion."""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from typing import Any

from pydantic import Field, ValidationError

from darijadesk.domain.errors import DarijaDeskError
from darijadesk.domain.models import FrozenModel, Session
from darijadesk.domain.ports import (
    Clock,
    DeliveryRepository,
    FaqRepository,
    HandoffRepository,
    OrderRepository,
    ProductRepository,
    ShopRepository,
)
from darijadesk.tools.base import Tool
from darijadesk.tools.catalog import build_search_products_tool
from darijadesk.tools.delivery import build_delivery_tool
from darijadesk.tools.handoff import HANDOFFS_PER_HOUR, build_handoff_tool
from darijadesk.tools.orders import build_order_status_tool
from darijadesk.tools.policy import build_policy_tool
from darijadesk.tools.shop_info import build_shop_info_tool

GENERIC_FAILURE = "The tool could not complete this request."
MAX_RESULT_CHARS = 8000


class ToolResult(FrozenModel):
    """Model-facing outcome of one tool call."""

    ok: bool = True
    data: dict[str, Any] = Field(default_factory=dict)
    message: str = ""
    failure_kind: str = ""


class ToolRegistry:
    """Holds the available tools and executes them with bounded inputs."""

    def __init__(self, tools: Iterable[Tool[Any]], *, timeout_seconds: float = 5.0) -> None:
        self._tools = {tool.name: tool for tool in tools}
        self._timeout = timeout_seconds

    def available(self, session: Session) -> Sequence[Tool[Any]]:
        """Return the tools this session may see."""
        return [
            tool
            for tool in self._tools.values()
            if not tool.requires_verified or session.customer_id is not None
        ]

    def schemas(self, session: Session) -> list[dict[str, Any]]:
        """Return OpenAI tool schemas for this session."""
        return [tool.schema() for tool in self.available(session)]

    def names(self, session: Session) -> list[str]:
        """Return the exposed tool names."""
        return [tool.name for tool in self.available(session)]

    async def execute(
        self,
        session: Session,
        name: str,
        arguments: dict[str, Any] | str,
    ) -> ToolResult:
        """Execute a tool, converting every expected failure into a generic result."""
        tool = self._tools.get(name)
        if tool is None or (tool.requires_verified and session.customer_id is None):
            return ToolResult(ok=False, message=GENERIC_FAILURE, failure_kind="unknown")

        payload = self._parse(arguments)
        if payload is None:
            return ToolResult(ok=False, message=GENERIC_FAILURE, failure_kind="malformed")

        try:
            data = await tool.invoke(session, payload, self._timeout)
        except ValidationError:
            return ToolResult(ok=False, message=GENERIC_FAILURE, failure_kind="invalid")
        except (DarijaDeskError, TimeoutError):
            return ToolResult(ok=False, message=GENERIC_FAILURE, failure_kind="error")
        return ToolResult(ok=True, data=_bounded(data))

    @staticmethod
    def _parse(arguments: dict[str, Any] | str) -> dict[str, Any] | None:
        if isinstance(arguments, str):
            try:
                decoded: object = json.loads(arguments)
            except json.JSONDecodeError:
                return None
        else:
            decoded = arguments
        return decoded if isinstance(decoded, dict) else None


def _bounded(data: dict[str, Any]) -> dict[str, Any]:
    """Cap huge tool payloads before they reach the model."""
    serialized = json.dumps(data, ensure_ascii=False, default=str)
    if len(serialized) <= MAX_RESULT_CHARS:
        return data
    return {"truncated": True, "preview": serialized[:MAX_RESULT_CHARS]}


def build_registry(
    *,
    products: ProductRepository,
    delivery: DeliveryRepository,
    faq: FaqRepository,
    shop: ShopRepository,
    orders: OrderRepository,
    handoffs: HandoffRepository,
    clock: Clock,
    timeout_seconds: float = 5.0,
    handoff_limit: int = HANDOFFS_PER_HOUR,
) -> ToolRegistry:
    """Assemble the default tool set."""
    return ToolRegistry(
        [
            build_search_products_tool(products),
            build_delivery_tool(delivery),
            build_policy_tool(shop),
            build_shop_info_tool(faq),
            build_order_status_tool(orders),
            build_handoff_tool(handoffs, clock, limit=handoff_limit),
        ],
        timeout_seconds=timeout_seconds,
    )
