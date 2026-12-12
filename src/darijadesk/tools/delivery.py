"""Delivery zones and fees."""

from __future__ import annotations

from pydantic import Field

from darijadesk.domain.models import Session
from darijadesk.domain.ports import DeliveryRepository
from darijadesk.security.redact import clean_text
from darijadesk.tools.base import Tool, ToolInput


class DeliveryInfoInput(ToolInput):
    """Arguments of get_delivery_info."""

    wilaya: str = Field(min_length=2, max_length=40)


def build_delivery_tool(delivery: DeliveryRepository) -> Tool[DeliveryInfoInput]:
    """Return the delivery lookup tool bound to a delivery repository."""

    def run(session: Session, arguments: DeliveryInfoInput) -> dict[str, object]:
        zone = delivery.find(arguments.wilaya)
        note = (
            "This wilaya is not in the delivery table; the default zone applies."
            if zone.is_default
            else "Wilaya covered by the delivery table."
        )
        return {
            "wilaya": clean_text(arguments.wilaya, 40),
            "zone": zone.zone,
            "fee_dzd": zone.fee_dzd,
            "eta_days": zone.eta_days,
            "is_default": zone.is_default,
            "note": note,
        }

    return Tool(
        name="get_delivery_info",
        description=(
            "Return the delivery zone, fee in DZD and estimated days for a wilaya. "
            "Unknown wilayas fall back to the default zone with a note."
        ),
        input_model=DeliveryInfoInput,
        handler=run,
    )
