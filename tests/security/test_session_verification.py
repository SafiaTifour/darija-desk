"""Verification is deterministic and never driven by the model."""

from __future__ import annotations

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlCustomerRepository,
    SqlOrderRepository,
    SqlSessionRepository,
)
from darijadesk.domain.errors import SessionLockedError
from darijadesk.security.session import SessionService, hash_channel_id
from support import FIXED_NOW, MutableClock

SECRET = "unit-test-secret"


def _order_for(database: Database, customer_id: str) -> str:
    with database.connect() as connection:
        row = connection.execute(
            "SELECT id FROM orders WHERE customer_id = ? ORDER BY id LIMIT 1",
            (customer_id,),
        ).fetchone()
    assert row is not None
    return str(row["id"])


def _service(database: Database, clock: MutableClock) -> SessionService:
    return SessionService(
        sessions=SqlSessionRepository(database),
        customers=SqlCustomerRepository(database),
        orders=SqlOrderRepository(database),
        clock=clock,
        hash_secret=SECRET,
    )


@pytest.mark.security
def test_channel_ids_are_hashed_with_the_secret() -> None:
    first = hash_channel_id("telegram-42", SECRET)
    assert first == hash_channel_id("telegram-42", SECRET)
    assert first != hash_channel_id("telegram-42", "another-secret")
    assert first != hash_channel_id("telegram-43", SECRET)
    assert "telegram-42" not in first
    assert len(first) == 64


@pytest.mark.security
def test_verification_requires_matching_phone_and_order(
    seeded: Database, clock: MutableClock
) -> None:
    service = _service(seeded, clock)
    customer = SqlCustomerRepository(seeded).get("C001")
    assert customer is not None
    order_id = _order_for(seeded, "C001")
    other_order = _order_for(seeded, "C002")

    assert service.verify("user-a", customer.phone, order_id) is True
    assert service.begin("user-a").customer_id == "C001"

    assert service.verify("user-b", customer.phone, other_order) is False
    assert service.begin("user-b").customer_id is None


@pytest.mark.security
def test_three_failures_lock_the_session_for_fifteen_minutes(
    seeded: Database, clock: MutableClock
) -> None:
    service = _service(seeded, clock)
    customer = SqlCustomerRepository(seeded).get("C001")
    assert customer is not None
    order_id = _order_for(seeded, "C001")

    for _ in range(3):
        assert service.verify("user-c", "0500000000", order_id) is False

    with pytest.raises(SessionLockedError):
        service.verify("user-c", customer.phone, order_id)

    clock.advance(minutes=16)
    assert service.verify("user-c", customer.phone, order_id) is True


@pytest.mark.security
def test_verification_expires_after_thirty_minutes_of_inactivity(
    seeded: Database, clock: MutableClock
) -> None:
    service = _service(seeded, clock)
    customer = SqlCustomerRepository(seeded).get("C001")
    assert customer is not None
    order_id = _order_for(seeded, "C001")
    assert service.verify("user-d", customer.phone, order_id) is True

    clock.advance(minutes=31)
    assert service.begin("user-d").customer_id is None


@pytest.mark.security
def test_activity_refreshes_the_verification_window(seeded: Database, clock: MutableClock) -> None:
    service = _service(seeded, clock)
    customer = SqlCustomerRepository(seeded).get("C001")
    assert customer is not None
    assert service.verify("user-e", customer.phone, _order_for(seeded, "C001")) is True

    clock.advance(minutes=20)
    assert service.begin("user-e").customer_id == "C001"
    clock.advance(minutes=20)
    assert service.begin("user-e").customer_id == "C001"


@pytest.mark.security
def test_logout_clears_verification(seeded: Database, clock: MutableClock) -> None:
    service = _service(seeded, clock)
    customer = SqlCustomerRepository(seeded).get("C001")
    assert customer is not None
    assert service.verify("user-f", customer.phone, _order_for(seeded, "C001")) is True

    service.logout("user-f")
    assert service.begin("user-f").customer_id is None


@pytest.mark.security
def test_an_idle_session_starts_a_new_token_budget(seeded: Database, clock: MutableClock) -> None:
    sessions = SqlSessionRepository(seeded)
    service = _service(seeded, clock)
    sessions.save(service.begin("user-g").model_copy(update={"tokens_used": 15_000}))
    sessions.save(service.begin("user-h").model_copy(update={"tokens_used": 15_000}))

    clock.advance(minutes=20)
    assert service.begin("user-g").tokens_used == 15_000

    clock.advance(minutes=11)
    assert service.begin("user-h").tokens_used == 0


@pytest.mark.security
def test_sessions_store_only_hashes(seeded: Database, clock: MutableClock) -> None:
    service = _service(seeded, clock)
    service.begin("raw-telegram-id")
    with seeded.connect() as connection:
        rows = connection.execute("SELECT session_hash FROM sessions").fetchall()
    assert rows
    assert all(row["session_hash"] != "raw-telegram-id" for row in rows)


def test_begin_returns_a_fresh_session_at_first_use(seeded: Database, clock: MutableClock) -> None:
    session = _service(seeded, clock).begin("brand-new")
    assert session.customer_id is None
    assert session.last_seen == FIXED_NOW
