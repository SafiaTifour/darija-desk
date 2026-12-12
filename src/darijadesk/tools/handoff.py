"""Human handoff with redaction and a per-session rate limit."""

from __future__ import annotations

from datetime import timedelta
from enum import StrEnum

from pydantic import Field

from darijadesk.domain.errors import ToolExecutionError
from darijadesk.domain.models import HandoffReason, Session
from darijadesk.domain.ports import Clock, HandoffRepository
from darijadesk.security.redact import clean_text, redact_pii
from darijadesk.tools.base import Tool, ToolInput

HANDOFFS_PER_HOUR = 3
SUMMARY_LIMIT = 500


class EscalationReason(StrEnum):
    """Reasons the model may use when escalating."""

    REFUND_REQUEST = "refund_request"
    CANCELLATION_REQUEST = "cancellation_request"
    EXCHANGE_REQUEST = "exchange_request"
    PAYMENT_PROBLEM = "payment_problem"
    DAMAGED_ITEM = "damaged_item"
    WRONG_ITEM = "wrong_item"
    ANGER_OR_LEGAL = "anger_or_legal"
    HUMAN_REQUEST = "human_request"
    UNRESOLVED = "unresolved"
    ORDER_NOT_FOUND = "order_not_found"


class HandoffInput(ToolInput):
    """Arguments of escalate_to_human."""

    reason: EscalationReason
    summary: str = Field(min_length=2, max_length=SUMMARY_LIMIT)


def build_handoff_tool(
    handoffs: HandoffRepository,
    clock: Clock,
    *,
    limit: int = HANDOFFS_PER_HOUR,
) -> Tool[HandoffInput]:
    """Return the escalation tool bound to the handoff queue."""

    def run(session: Session, arguments: HandoffInput) -> dict[str, object]:
        now = clock.now()
        if handoffs.count_since(session.session_hash, now - timedelta(hours=1)) >= limit:
            raise ToolExecutionError("handoff limit reached")
        summary = clean_text(redact_pii(arguments.summary), SUMMARY_LIMIT)
        handoffs.create(
            session.session_hash,
            HandoffReason(arguments.reason.value),
            summary,
            now,
        )
        return {"status": "escalated", "reason": arguments.reason.value}

    return Tool(
        name="escalate_to_human",
        description=(
            "Create a human handoff when the customer asks for a refund, cancellation, "
            "exchange, payment help, reports a damaged or wrong item, is angry, or asks "
            "for a person. Summarize the request without repeating personal data."
        ),
        input_model=HandoffInput,
        handler=run,
    )
