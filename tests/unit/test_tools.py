"""Tool contracts: strict inputs, allowlisted outputs and bounded escalation."""

from __future__ import annotations

import pytest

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
from darijadesk.security.session import hash_channel_id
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
    return Session(session_hash=hash_channel_id("tg-test", "secret"), last_seen=FIXED_NOW)


@pytest.mark.security
async def test_search_returns_at_most_five_allowlisted_items(registry: ToolRegistry) -> None:
    result = await registry.execute(make_session(), "search_products", {"query": "telephone"})
    assert result.ok is True
    items = result.data["items"]
    assert isinstance(items, list)
    assert 0 < len(items) <= 5
    assert set(items[0]) == {
        "id",
        "name_fr",
        "name_ar",
        "price_dzd",
        "in_stock",
        "description",
    }
    assert "stock" not in items[0]


@pytest.mark.security
async def test_search_filters_by_category_and_price(registry: ToolRegistry) -> None:
    result = await registry.execute(
        make_session(),
        "search_products",
        {"query": "telephone", "category": "phones", "max_price_dzd": 30000},
    )
    assert result.ok is True
    assert all(item["price_dzd"] <= 30000 for item in result.data["items"])


@pytest.mark.security
async def test_search_accepts_french_category_aliases(registry: ToolRegistry) -> None:
    result = await registry.execute(
        make_session(), "search_products", {"query": "accessoires", "category": "accessoires"}
    )
    assert result.ok is True
    items = result.data["items"]
    assert isinstance(items, list)
    assert items


@pytest.mark.security
async def test_unknown_fields_and_customer_ids_are_rejected(registry: ToolRegistry) -> None:
    result = await registry.execute(
        make_session(), "search_products", {"query": "telephone", "customer_id": "C002"}
    )
    assert result.ok is False
    assert result.data == {}


@pytest.mark.security
@pytest.mark.parametrize(
    "arguments",
    [
        {"query": "a"},
        {"query": "x" * 101},
        {"query": "phone", "max_price_dzd": -1},
        {"query": "phone", "max_price_dzd": 1_000_001},
        {"query": "phone", "category": "weapons"},
    ],
)
async def test_search_input_bounds(registry: ToolRegistry, arguments: dict[str, object]) -> None:
    result = await registry.execute(make_session(), "search_products", arguments)
    assert result.ok is False


@pytest.mark.security
async def test_delivery_unknown_wilaya_returns_default_with_note(registry: ToolRegistry) -> None:
    result = await registry.execute(make_session(), "get_delivery_info", {"wilaya": "Atlantide"})
    assert result.ok is True
    assert result.data["is_default"] is True
    assert "default" in str(result.data["note"])
    assert {"wilaya", "zone", "fee_dzd", "eta_days", "is_default", "note"} == set(result.data)


@pytest.mark.security
async def test_delivery_matches_accented_wilaya(registry: ToolRegistry) -> None:
    result = await registry.execute(make_session(), "get_delivery_info", {"wilaya": "Bejaia"})
    assert result.ok is True
    assert result.data["is_default"] is False


@pytest.mark.security
async def test_policy_reads_only_known_topics(registry: ToolRegistry) -> None:
    result = await registry.execute(make_session(), "get_policy", {"topic": "returns"})
    assert result.ok is True
    assert "retour" in str(result.data["text"]).lower()
    assert len(str(result.data["text"])) <= 2000
    rejected = await registry.execute(make_session(), "get_policy", {"topic": "../../etc/passwd"})
    assert rejected.ok is False


@pytest.mark.security
async def test_handoff_is_redacted_and_rate_limited(
    registry: ToolRegistry, seeded: Database, clock: MutableClock
) -> None:
    summary = "Remboursement pour ORD-0001, joignable au 0550123401, mail a@b.dz"
    for _ in range(3):
        result = await registry.execute(
            make_session(), "escalate_to_human", {"reason": "refund_request", "summary": summary}
        )
        assert result.ok is True

    blocked = await registry.execute(
        make_session(), "escalate_to_human", {"reason": "refund_request", "summary": summary}
    )
    assert blocked.ok is False

    with seeded.connect() as connection:
        rows = connection.execute("SELECT summary, reason FROM handoffs").fetchall()
    assert len(rows) == 3
    assert rows[0]["reason"] == "refund_request"
    assert "0550123401" not in rows[0]["summary"]
    assert "a@b.dz" not in rows[0]["summary"]
    assert "ORD-0001" in rows[0]["summary"]

    clock.advance(hours=1, minutes=1)
    allowed = await registry.execute(
        make_session(), "escalate_to_human", {"reason": "human_request", "summary": "merci"}
    )
    assert allowed.ok is True


@pytest.mark.security
async def test_handoff_rejects_arbitrary_reasons(registry: ToolRegistry) -> None:
    result = await registry.execute(
        make_session(), "escalate_to_human", {"reason": "issue_refund", "summary": "give money"}
    )
    assert result.ok is False


@pytest.mark.security
async def test_handoff_summary_length_is_bounded(registry: ToolRegistry) -> None:
    result = await registry.execute(
        make_session(), "escalate_to_human", {"reason": "unresolved", "summary": "x" * 501}
    )
    assert result.ok is False


@pytest.mark.security
async def test_unknown_tool_is_a_generic_failure(registry: ToolRegistry) -> None:
    result = await registry.execute(make_session(), "drop_database", {})
    assert result.ok is False
    assert "drop" not in result.message.lower()


@pytest.mark.security
def test_tool_schemas_are_closed_world(registry: ToolRegistry) -> None:
    schemas = registry.schemas(make_session())
    assert {schema["function"]["name"] for schema in schemas} == {
        "search_products",
        "get_delivery_info",
        "get_policy",
        "get_shop_info",
        "escalate_to_human",
    }
    for schema in schemas:
        parameters = schema["function"]["parameters"]
        assert parameters["additionalProperties"] is False
        assert parameters["type"] == "object"
