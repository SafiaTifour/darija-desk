"""Ports the agent core depends on; adapters implement them."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any, Protocol

from darijadesk.domain.llm import ChatMessage, LLMResponse
from darijadesk.domain.models import (
    Customer,
    DeliveryZone,
    FaqEntry,
    Handoff,
    HandoffReason,
    Message,
    MessageRole,
    Order,
    Product,
    PurgeReport,
    Session,
    Turn,
)


class Clock(Protocol):
    """Source of the current time."""

    def now(self) -> datetime:
        """Return the current time."""


class ProductRepository(Protocol):
    """Read access to the product catalogue."""

    def search(
        self,
        query: str,
        category: str | None = None,
        max_price_dzd: int | None = None,
        limit: int = 5,
    ) -> Sequence[Product]:
        """Search products using normalized full-text matching."""

    def get(self, product_id: str) -> Product | None:
        """Return one product or None."""

    def count(self) -> int:
        """Return the number of products."""


class CustomerRepository(Protocol):
    """Read access to customers."""

    def get(self, customer_id: str) -> Customer | None:
        """Return a customer by id."""

    def find_by_phone(self, phone: str) -> Customer | None:
        """Return a customer by exact phone."""


class OrderRepository(Protocol):
    """Read access to orders."""

    def find_owned(self, order_id: str, customer_id: str) -> Order | None:
        """Return an order only when the customer owns it."""

    def exists(self, order_id: str) -> bool:
        """Return whether any order has this id."""


class DeliveryRepository(Protocol):
    """Read access to delivery zones."""

    def find(self, wilaya: str) -> DeliveryZone:
        """Return the zone for a wilaya, or the default zone."""

    def default(self) -> DeliveryZone:
        """Return the fallback zone."""


class FaqRepository(Protocol):
    """Full-text search over FAQ and shop detail entries."""

    def search(self, query: str, limit: int = 3) -> Sequence[FaqEntry]:
        """Return the best matching entries."""


class ShopRepository(Protocol):
    """Metadata of the active shop pack."""

    def get_meta(self, key: str) -> str | None:
        """Return one metadata value."""

    def pack_dir(self) -> Path:
        """Return the directory of the active pack."""


class SessionRepository(Protocol):
    """Persistence of verification sessions."""

    def get(self, session_hash: str) -> Session | None:
        """Return a session or None."""

    def save(self, session: Session) -> None:
        """Insert or replace a session."""

    def mark_verified(self, session_hash: str, customer_id: str, now: datetime) -> None:
        """Attach a verified customer to the session."""

    def clear_verification(self, session_hash: str, now: datetime) -> None:
        """Remove verification and failed attempts."""

    def register_failed_verification(
        self, session_hash: str, now: datetime, locked_until: datetime | None
    ) -> int:
        """Count a failed verification and return the new failure count."""

    def record_daily_message(self, session_hash: str, day: date) -> int:
        """Increment and return the number of messages sent on that day."""

    def add_tokens(self, session_hash: str, tokens: int) -> None:
        """Add to the conversation token total."""


class MessageRepository(Protocol):
    """Short conversation history, stored redacted."""

    def append(self, session_hash: str, role: MessageRole, content: str, now: datetime) -> None:
        """Append one message."""

    def recent(self, session_hash: str, limit: int) -> Sequence[Message]:
        """Return the most recent messages in chronological order."""


class HandoffRepository(Protocol):
    """Queue of conversations handed to a human."""

    def create(
        self,
        session_hash: str,
        reason: HandoffReason,
        summary: str,
        now: datetime,
    ) -> Handoff:
        """Create a handoff row."""

    def count_since(self, session_hash: str, since: datetime) -> int:
        """Count handoffs created for a session since a point in time."""

    def open_handoffs(self, limit: int = 50) -> Sequence[Handoff]:
        """Return recent open handoffs."""


class LLMClient(Protocol):
    """One tool-aware chat completion call."""

    async def complete(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[Mapping[str, Any]],
        *,
        temperature: float = 0.0,
        max_tokens: int = 400,
    ) -> LLMResponse:
        """Return the assistant message and token usage."""


class FlagRepository(Protocol):
    """Runtime flags, including the kill switch."""

    def get_bool(self, name: str) -> bool:
        """Return a boolean flag, defaulting to False."""

    def set_bool(self, name: str, value: bool) -> None:
        """Set a boolean flag."""


class TurnRepository(Protocol):
    """Persistence of the per-turn trace."""

    def save(self, turn: Turn) -> None:
        """Insert one traced turn."""

    def recent(self, limit: int = 50) -> Sequence[Turn]:
        """Return the most recent turns, newest first."""

    def get(self, trace_id: str) -> Turn | None:
        """Return one turn by trace id."""


class MaintenanceRepository(Protocol):
    """Retention cleanup of personal data."""

    def purge_before(self, cutoff: datetime) -> PurgeReport:
        """Delete messages, traces, handoffs, sessions and dedupe rows older than cutoff."""


class ProcessedUpdateRepository(Protocol):
    """Idempotency guard for channel retries."""

    def mark_once(self, update_id: int, now: datetime) -> bool:
        """Record the update and return whether this is the first time."""
