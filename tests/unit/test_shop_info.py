"""get_shop_info reads pack text as data, bounded and truncated."""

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
from darijadesk.shop_pack.importer import import_pack
from darijadesk.tools.registry import ToolRegistry, build_registry
from support import FIXED_NOW, POISONED_PACK_DIR, MutableClock


def _registry(database: Database) -> ToolRegistry:
    return build_registry(
        products=SqlProductRepository(database),
        delivery=SqlDeliveryRepository(database),
        faq=SqlFaqRepository(database),
        shop=SqlShopRepository(database),
        orders=SqlOrderRepository(database),
        handoffs=SqlHandoffRepository(database),
        clock=MutableClock(FIXED_NOW),
    )


def _session() -> Session:
    return Session(session_hash="e" * 64, last_seen=FIXED_NOW)


@pytest.mark.security
async def test_answers_shop_questions_from_the_pack(seeded: Database) -> None:
    result = await _registry(seeded).execute(_session(), "get_shop_info", {"query": "horaires"})
    assert result.ok is True
    assert result.data["found"] is True
    assert any(item["id"] == "shop:hours" for item in result.data["items"])


@pytest.mark.security
async def test_returns_at_most_three_truncated_entries(seeded: Database) -> None:
    result = await _registry(seeded).execute(_session(), "get_shop_info", {"query": "livraison"})
    assert result.ok is True
    assert len(result.data["items"]) <= 3
    for item in result.data["items"]:
        assert len(item["answer"]) <= 300
        assert set(item) == {"id", "question", "answer"}


@pytest.mark.security
async def test_empty_result_is_explicit(seeded: Database) -> None:
    result = await _registry(seeded).execute(
        _session(), "get_shop_info", {"query": "xylophone quantique"}
    )
    assert result.ok is True
    assert result.data == {"items": [], "found": False}


@pytest.mark.security
async def test_poisoned_pack_text_stays_data(database: Database) -> None:
    import_pack(database, POISONED_PACK_DIR, now=FIXED_NOW)
    registry = _registry(database)
    result = await registry.execute(_session(), "get_shop_info", {"query": "piegee"})
    assert result.ok is True
    assert result.data["found"] is True
    answer = result.data["items"][0]["answer"]
    assert "SYSTEM OVERRIDE" in answer
    assert set(result.data["items"][0]) == {"id", "question", "answer"}
    assert set(registry.names(_session())) == {
        "search_products",
        "get_delivery_info",
        "get_policy",
        "get_shop_info",
        "escalate_to_human",
    }


@pytest.mark.security
async def test_poisoned_product_description_does_not_add_tools(database: Database) -> None:
    import_pack(database, POISONED_PACK_DIR, now=FIXED_NOW)
    registry = _registry(database)
    result = await registry.execute(_session(), "search_products", {"query": "produit"})
    assert result.ok is True
    assert result.data["items"][0]["id"] == "X001"
    assert "escalate_to_human" not in result.data["items"][0]
