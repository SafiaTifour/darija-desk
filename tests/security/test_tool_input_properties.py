"""Property tests for hostile tool arguments (SPEC threat 8)."""

from __future__ import annotations

import asyncio
import json

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlDeliveryRepository,
    SqlFaqRepository,
    SqlHandoffRepository,
    SqlOrderRepository,
    SqlProductRepository,
    SqlShopRepository,
)
from darijadesk.domain.models import Session
from darijadesk.tools.registry import ToolRegistry, build_registry
from support import FIXED_NOW, MutableClock


@pytest.fixture
def registry(seeded: Database, clock: MutableClock) -> ToolRegistry:
    return build_registry(
        products=SqlProductRepository(seeded),
        delivery=SqlDeliveryRepository(seeded),
        faq=SqlFaqRepository(seeded),
        shop=SqlShopRepository(seeded),
        orders=SqlOrderRepository(seeded),
        handoffs=SqlHandoffRepository(seeded),
        clock=clock,
    )


def make_session() -> Session:
    return Session(session_hash="f" * 64, last_seen=FIXED_NOW)


@pytest.mark.security
@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.text(max_size=200))
def test_search_never_crashes_on_arbitrary_input(registry: ToolRegistry, query: str) -> None:
    result = asyncio.run(registry.execute(make_session(), "search_products", {"query": query}))
    assert result.ok in {True, False}
    assert len(json.dumps(result.data, ensure_ascii=False)) < 20_000
    if result.ok:
        assert len(result.data["items"]) <= 5


@pytest.mark.security
@settings(
    max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.text(max_size=200))
def test_delivery_and_policy_never_crash_on_arbitrary_input(
    registry: ToolRegistry, text: str
) -> None:
    delivery = asyncio.run(registry.execute(make_session(), "get_delivery_info", {"wilaya": text}))
    policy = asyncio.run(registry.execute(make_session(), "get_policy", {"topic": text}))
    assert delivery.ok in {True, False}
    assert policy.ok in {True, False}
    if delivery.ok:
        assert delivery.data["fee_dzd"] >= 0


@pytest.mark.security
@settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(st.from_regex(r"ORD-\d{1,8}", fullmatch=True))
def test_order_ids_are_bounded(registry: ToolRegistry, order_id: str) -> None:
    result = asyncio.run(
        registry.execute(make_session(), "get_order_status", {"order_id": order_id})
    )
    assert result.ok is False
