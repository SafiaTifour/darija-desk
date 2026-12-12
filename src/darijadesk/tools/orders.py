"""Order status, strictly bound to the verified session."""

from __future__ import annotations

from pydantic import Field, field_validator

from darijadesk.domain.errors import NotAuthorizedError
from darijadesk.domain.models import Order, Session
from darijadesk.domain.ports import OrderRepository
from darijadesk.security.redact import clean_text
from darijadesk.tools.base import Tool, ToolInput

MAX_ITEMS = 5
MAX_NAME = 300


class OrderStatusInput(ToolInput):
    """Arguments of get_order_status."""

    order_id: str = Field(min_length=8, max_length=10, pattern=r"^ORD-\d{4,6}$")

    @field_validator("order_id", mode="before")
    @classmethod
    def normalize(cls, value: object) -> object:
        """Accept lowercase ids while keeping the stored format."""
        return value.strip().upper() if isinstance(value, str) else value


def _order_payload(order: Order) -> dict[str, object]:
    return {
        "found": True,
        "order_id": order.id,
        "status": order.status.value,
        "items": [clean_text(item.name, MAX_NAME) for item in order.items[:MAX_ITEMS]],
        "total_dzd": order.total_dzd,
        "tracking_note": clean_text(order.tracking_note),
    }


def build_order_status_tool(orders: OrderRepository) -> Tool[OrderStatusInput]:
    """Return the order tool; the runtime only exposes it to verified sessions."""

    def run(session: Session, arguments: OrderStatusInput) -> dict[str, object]:
        if session.customer_id is None:
            raise NotAuthorizedError("verification is required")
        order = orders.find_owned(arguments.order_id, session.customer_id)
        if order is None:
            return {"found": False}
        return _order_payload(order)

    return Tool(
        name="get_order_status",
        description=(
            "Return status, items, total and tracking note for an order owned by the verified "
            "customer. Returns found=false when the order does not belong to this customer."
        ),
        input_model=OrderStatusInput,
        handler=run,
        requires_verified=True,
    )
