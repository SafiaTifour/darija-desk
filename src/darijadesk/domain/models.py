"""Frozen domain models."""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class FrozenModel(BaseModel):
    """Base model: immutable and closed to unknown fields."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class Category(StrEnum):
    PHONES = "phones"
    ACCESSORIES = "accessories"
    CLOTHING = "clothing"
    HOME = "home"


class DeliveryZone(FrozenModel):
    wilaya: str
    zone: str
    fee_dzd: int = Field(ge=0)
    eta_days: int = Field(ge=0)
    is_default: bool = False


class Product(FrozenModel):
    id: str
    name_fr: str
    name_ar: str
    category: str
    price_dzd: int = Field(ge=0)
    stock: int = Field(ge=0)
    description: str = ""


class Customer(FrozenModel):
    id: str
    name: str
    phone: str


class OrderItem(FrozenModel):
    product_id: str
    name: str
    quantity: int = Field(gt=0)
    unit_price_dzd: int = Field(ge=0)


class OrderStatus(StrEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    SHIPPED = "shipped"
    DELIVERED = "delivered"
    RETURNED = "returned"


class Order(FrozenModel):
    id: str
    customer_id: str
    status: OrderStatus
    items: tuple[OrderItem, ...]
    total_dzd: int = Field(ge=0)
    tracking_note: str
    created_at: datetime


class FaqEntry(FrozenModel):
    id: str
    question: str
    answer: str


class HandoffReason(StrEnum):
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
    TECHNICAL_FAILURE = "technical_failure"
    BUDGET_EXCEEDED = "budget_exceeded"
    KILL_SWITCH = "kill_switch"
    GUARDRAIL = "guardrail"
    RATE_LIMIT = "rate_limit"


class Handoff(FrozenModel):
    id: int
    session_hash: str
    reason: HandoffReason
    summary: str
    status: str
    created_at: datetime


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


class Message(FrozenModel):
    role: MessageRole
    content: str
    created_at: datetime


class Session(FrozenModel):
    session_hash: str
    customer_id: str | None = None
    verified_at: datetime | None = None
    last_seen: datetime
    failed_verifications: int = 0
    locked_until: datetime | None = None
    tokens_used: int = 0
    messages_today: int = 0
    messages_date: date | None = None


class TurnStep(FrozenModel):
    """One timed model or tool call inside a turn."""

    kind: str
    name: str
    status: str = "ok"
    duration_ms: int = Field(default=0, ge=0)
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    args_json: str = "{}"


class Turn(FrozenModel):
    """One traced customer turn, as persisted in the turns table."""

    trace_id: str
    ts: datetime
    session_hash: str
    prompt_version: str
    prompt_sha256: str
    shop_pack_hash: str
    model: str
    outcome: str
    tokens_in: int = Field(default=0, ge=0)
    tokens_out: int = Field(default=0, ge=0)
    cost_usd: float = Field(default=0.0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    steps: tuple[TurnStep, ...] = ()
    guardrail_events: tuple[str, ...] = ()
    error: str | None = None


class PurgeReport(FrozenModel):
    """Rows removed by one retention purge."""

    messages: int = Field(default=0, ge=0)
    turns: int = Field(default=0, ge=0)
    handoffs: int = Field(default=0, ge=0)
    sessions: int = Field(default=0, ge=0)
    processed_updates: int = Field(default=0, ge=0)

    @property
    def total(self) -> int:
        return self.messages + self.turns + self.handoffs + self.sessions + self.processed_updates
