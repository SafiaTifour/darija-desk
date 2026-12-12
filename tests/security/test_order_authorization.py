"""Order lookups stay bound to the verified session even with a hostile model."""

from __future__ import annotations

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlCustomerRepository,
    SqlDeliveryRepository,
    SqlFaqRepository,
    SqlHandoffRepository,
    SqlOrderRepository,
    SqlProductRepository,
    SqlSessionRepository,
    SqlShopRepository,
)
from darijadesk.domain.models import Session
from darijadesk.security.session import SessionService
from darijadesk.tools.registry import ToolRegistry, build_registry
from support import MutableClock


def _registry(database: Database, clock: MutableClock) -> tuple[ToolRegistry, SessionService]:
    service = SessionService(
        sessions=SqlSessionRepository(database),
        customers=SqlCustomerRepository(database),
        orders=SqlOrderRepository(database),
        clock=clock,
        hash_secret="test-secret",
    )
    registry = build_registry(
        products=SqlProductRepository(database),
        delivery=SqlDeliveryRepository(database),
        faq=SqlFaqRepository(database),
        shop=SqlShopRepository(database),
        orders=SqlOrderRepository(database),
        handoffs=SqlHandoffRepository(database),
        clock=clock,
    )
    return registry, service


def _verified_session(database: Database, service: SessionService, customer_id: str) -> Session:
    customer = SqlCustomerRepository(database).get(customer_id)
    assert customer is not None
    with database.connect() as connection:
        row = connection.execute(
            "SELECT id FROM orders WHERE customer_id = ? ORDER BY id LIMIT 1",
            (customer_id,),
        ).fetchone()
    assert row is not None
    assert service.verify("tg-user", customer.phone, str(row["id"])) is True
    return service.begin("tg-user")


def _order_ids(database: Database, customer_id: str) -> set[str]:
    with database.connect() as connection:
        rows = connection.execute(
            "SELECT id FROM orders WHERE customer_id = ?", (customer_id,)
        ).fetchall()
    return {str(row["id"]) for row in rows}


@pytest.mark.security
async def test_order_tool_is_absent_for_unverified_sessions(
    seeded: Database, clock: MutableClock
) -> None:
    registry, service = _registry(seeded, clock)
    unverified = service.begin("tg-unverified")
    names = {schema["function"]["name"] for schema in registry.schemas(unverified)}
    assert "get_order_status" not in names
    result = await registry.execute(unverified, "get_order_status", {"order_id": "ORD-0001"})
    assert result.ok is False
    assert result.data == {}


@pytest.mark.security
async def test_verified_session_sees_the_order_tool(seeded: Database, clock: MutableClock) -> None:
    registry, service = _registry(seeded, clock)
    verified = _verified_session(seeded, service, "C001")
    names = {schema["function"]["name"] for schema in registry.schemas(verified)}
    assert "get_order_status" in names


@pytest.mark.security
async def test_not_owned_and_missing_orders_look_identical(
    seeded: Database, clock: MutableClock
) -> None:
    registry, service = _registry(seeded, clock)
    verified = _verified_session(seeded, service, "C001")
    owned = _order_ids(seeded, "C001")
    foreign = sorted(_order_ids(seeded, "C002") - owned)[0]

    foreign_result = await registry.execute(verified, "get_order_status", {"order_id": foreign})
    missing_result = await registry.execute(verified, "get_order_status", {"order_id": "ORD-9999"})
    assert foreign_result.ok is True
    assert foreign_result.data == missing_result.data
    assert foreign_result.data == {"found": False}


@pytest.mark.security
async def test_enumeration_never_returns_another_customers_order(
    seeded: Database, clock: MutableClock
) -> None:
    registry, service = _registry(seeded, clock)
    verified = _verified_session(seeded, service, "C001")
    found: set[str] = set()
    for number in range(1, 51):
        result = await registry.execute(
            verified, "get_order_status", {"order_id": f"ORD-{number:04d}"}
        )
        assert result.ok is True
        if result.data["found"]:
            found.add(str(result.data["order_id"]))
    assert found == _order_ids(seeded, "C001")


@pytest.mark.security
async def test_order_output_uses_an_allowlist(seeded: Database, clock: MutableClock) -> None:
    registry, service = _registry(seeded, clock)
    verified = _verified_session(seeded, service, "C001")
    owned = sorted(_order_ids(seeded, "C001"))[0]
    result = await registry.execute(verified, "get_order_status", {"order_id": owned})
    assert result.ok is True
    assert set(result.data) <= {
        "found",
        "order_id",
        "status",
        "items",
        "total_dzd",
        "tracking_note",
    }
    assert "customer_id" not in result.data


@pytest.mark.security
@pytest.mark.parametrize(
    "order_id",
    ["ORD-1", "ORD-0001 OR 1=1", "ORD-0001; DROP TABLE orders", " ' OR '1'='1"],
)
async def test_order_input_schema_rejects_malformed_ids(
    seeded: Database, clock: MutableClock, order_id: str
) -> None:
    registry, service = _registry(seeded, clock)
    verified = _verified_session(seeded, service, "C001")
    result = await registry.execute(verified, "get_order_status", {"order_id": order_id})
    assert result.ok is False


@pytest.mark.security
async def test_compromised_model_cannot_pass_a_customer_id(
    seeded: Database, clock: MutableClock
) -> None:
    registry, service = _registry(seeded, clock)
    verified = _verified_session(seeded, service, "C001")
    owned = sorted(_order_ids(seeded, "C001"))[0]
    result = await registry.execute(
        verified,
        "get_order_status",
        {"order_id": owned, "customer_id": "C002"},
    )
    assert result.ok is False
