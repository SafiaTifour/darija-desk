"""Session-bound customer verification.

The model never decides who a customer is: the channel verifies a phone number
and an order id, and the resulting session carries the customer id into tools.
"""

from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta

from darijadesk.domain.errors import SessionLockedError
from darijadesk.domain.models import Session
from darijadesk.domain.ports import (
    Clock,
    CustomerRepository,
    OrderRepository,
    SessionRepository,
)


def hash_channel_id(channel_user_id: str, secret: str) -> str:
    """Return the HMAC-SHA256 session hash of a channel user id."""
    digest = hmac.new(secret.encode("utf-8"), channel_user_id.encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()


class SessionService:
    """Loads, creates and verifies sessions for one channel."""

    def __init__(
        self,
        *,
        sessions: SessionRepository,
        customers: CustomerRepository,
        orders: OrderRepository,
        clock: Clock,
        hash_secret: str,
        ttl_minutes: int = 30,
        max_failures: int = 3,
        lock_minutes: int = 15,
    ) -> None:
        self._sessions = sessions
        self._customers = customers
        self._orders = orders
        self._clock = clock
        self._secret = hash_secret
        self._ttl = timedelta(minutes=ttl_minutes)
        self._max_failures = max_failures
        self._lock = timedelta(minutes=lock_minutes)

    def session_hash(self, channel_user_id: str) -> str:
        """Return the stored identifier for a channel user; raw ids are never kept."""
        return hash_channel_id(channel_user_id, self._secret)

    def begin(self, channel_user_id: str) -> Session:
        """Return the session for this message, expiring stale conversations."""
        now = self._clock.now()
        session_hash = self.session_hash(channel_user_id)
        session = self._sessions.get(session_hash)
        if session is None:
            session = Session(session_hash=session_hash, last_seen=now)
        else:
            session = self._refresh(session, now)
        self._sessions.save(session)
        return session

    def _refresh(self, session: Session, now: datetime) -> Session:
        updates: dict[str, object] = {"last_seen": now}
        if session.locked_until is not None and session.locked_until <= now:
            updates["locked_until"] = None
            updates["failed_verifications"] = 0
        if now - session.last_seen > self._ttl:
            # An idle session is a new conversation; its token budget starts over.
            updates["customer_id"] = None
            updates["verified_at"] = None
            updates["tokens_used"] = 0
        return session.model_copy(update=updates)

    def verify(self, channel_user_id: str, phone: str, order_id: str) -> bool:
        """Verify that the phone and order belong to the same customer."""
        session = self.begin(channel_user_id)
        now = self._clock.now()
        if session.locked_until is not None and session.locked_until > now:
            raise SessionLockedError("verification is temporarily locked")

        customer = self._customers.find_by_phone(phone)
        if customer is not None and (
            self._orders.find_owned(order_id.strip().upper(), customer.id) is not None
        ):
            self._sessions.mark_verified(session.session_hash, customer.id, now)
            return True

        failures = session.failed_verifications + 1
        locked_until = now + self._lock if failures >= self._max_failures else None
        self._sessions.register_failed_verification(session.session_hash, now, locked_until)
        return False

    def logout(self, channel_user_id: str) -> None:
        """Forget the verified customer without deleting the conversation."""
        session = self.begin(channel_user_id)
        self._sessions.clear_verification(session.session_hash, self._clock.now())
