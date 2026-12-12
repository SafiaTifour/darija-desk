"""Repositories, seed determinism and session lifecycle."""

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlCustomerRepository,
    SqlDeliveryRepository,
    SqlFlagRepository,
    SqlHandoffRepository,
    SqlMessageRepository,
    SqlOrderRepository,
    SqlProductRepository,
    SqlSessionRepository,
    SqlShopRepository,
)
from darijadesk.adapters.storage.seed import seed_database
from darijadesk.domain.models import (
    HandoffReason,
    MessageRole,
    Session,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
PACK_DIR = REPO_ROOT / "shops" / "sample-electronics"
POISONED_PACK = REPO_ROOT / "tests" / "fixtures" / "poisoned-pack"
FIXED_NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.mark.integration
def test_seed_counts_and_pack_hash(seeded: Database) -> None:
    products = SqlProductRepository(seeded)
    assert products.count() == 24
    shop = SqlShopRepository(seeded)
    pack_hash = shop.get_meta("pack_hash")
    assert pack_hash is not None and len(pack_hash) == 64
    assert shop.pack_dir() == PACK_DIR.resolve()
    with seeded.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM customers").fetchone()[0] == 10
        assert connection.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 50
        assert connection.execute("SELECT COUNT(*) FROM faq").fetchone()[0] == 15


@pytest.mark.integration
def test_seeding_a_single_product_pack_builds_orders(tmp_path: Path) -> None:
    database = Database(tmp_path / "single.db")
    database.initialize()
    summary = seed_database(database, POISONED_PACK, now=FIXED_NOW)
    assert summary.orders == 50
    with database.connect() as connection:
        items = connection.execute(
            "SELECT items_json FROM orders WHERE id = 'ORD-0001'"
        ).fetchone()[0]
    assert len(json.loads(items)) == 1


@pytest.mark.integration
def test_seed_is_deterministic(database: Database) -> None:
    seed_database(database, PACK_DIR, now=FIXED_NOW)
    with database.connect() as connection:
        first = connection.execute(
            "SELECT status, items_json, total_dzd FROM orders WHERE id = 'ORD-0017'"
        ).fetchone()
    seed_database(database, PACK_DIR, now=FIXED_NOW)
    with database.connect() as connection:
        second = connection.execute(
            "SELECT status, items_json, total_dzd FROM orders WHERE id = 'ORD-0017'"
        ).fetchone()
    assert tuple(first) == tuple(second)
    assert SqlShopRepository(database).get_meta("pack_hash") is not None


@pytest.mark.integration
def test_order_ownership_and_existence(seeded: Database) -> None:
    orders = SqlOrderRepository(seeded)
    with seeded.connect() as connection:
        row = connection.execute(
            "SELECT id, customer_id FROM orders WHERE id = 'ORD-0001'"
        ).fetchone()
    owner = row["customer_id"]
    order = orders.find_owned("ord-0001", owner)
    assert order is not None and order.id == "ORD-0001"
    assert orders.find_owned("ORD-0001", "C999") is None
    assert orders.exists("ORD-0001") is True
    assert orders.exists("ORD-9999") is False


@pytest.mark.integration
def test_delivery_zone_lookup_normalizes_and_falls_back(seeded: Database) -> None:
    delivery = SqlDeliveryRepository(seeded)
    accented = delivery.find("Béjaïa")
    plain = delivery.find("bejaia")
    assert accented.fee_dzd == plain.fee_dzd
    fallback = delivery.find("Tindouf")
    assert fallback.is_default is True
    assert fallback.fee_dzd == 1200


@pytest.mark.integration
def test_session_lifecycle(seeded: Database) -> None:
    sessions = SqlSessionRepository(seeded)
    sessions.save(Session(session_hash="h1", last_seen=FIXED_NOW))
    sessions.mark_verified("h1", "C001", FIXED_NOW)
    verified = sessions.get("h1")
    assert verified is not None and verified.customer_id == "C001"
    assert verified.verified_at == FIXED_NOW

    lock_until = FIXED_NOW + timedelta(minutes=15)
    assert sessions.register_failed_verification("h1", FIXED_NOW, lock_until) == 1
    assert sessions.register_failed_verification("h1", FIXED_NOW, lock_until) == 2
    assert sessions.get("h1").failed_verifications == 2

    assert sessions.record_daily_message("h1", date(2026, 12, 1)) == 1
    assert sessions.record_daily_message("h1", date(2026, 12, 1)) == 2
    assert sessions.record_daily_message("h1", date(2026, 12, 2)) == 1

    sessions.add_tokens("h1", 120)
    assert sessions.get("h1").tokens_used == 120

    sessions.clear_verification("h1", FIXED_NOW)
    cleared = sessions.get("h1")
    assert cleared is not None
    assert cleared.customer_id is None
    assert cleared.failed_verifications == 0


@pytest.mark.integration
def test_messages_are_returned_in_order(seeded: Database) -> None:
    messages = SqlMessageRepository(seeded)
    for index in range(3):
        messages.append(
            "h1",
            MessageRole.USER if index % 2 == 0 else MessageRole.ASSISTANT,
            f"message {index}",
            FIXED_NOW,
        )
    recent = messages.recent("h1", 2)
    assert [message.content for message in recent] == ["message 1", "message 2"]


@pytest.mark.integration
def test_handoffs_and_flags(seeded: Database) -> None:
    handoffs = SqlHandoffRepository(seeded)
    handoff = handoffs.create(
        "h1", HandoffReason.REFUND_REQUEST, "demande de remboursement", FIXED_NOW
    )
    assert handoff.id > 0
    assert handoffs.count_since("h1", FIXED_NOW - timedelta(hours=1)) == 1
    assert handoffs.count_since("h1", FIXED_NOW + timedelta(hours=1)) == 0
    assert len(handoffs.open_handoffs()) == 1

    flags = SqlFlagRepository(seeded)
    assert flags.get_bool("kill_switch") is False
    flags.set_bool("kill_switch", True)
    assert flags.get_bool("kill_switch") is True


@pytest.mark.integration
def test_customer_lookup_by_phone(seeded: Database) -> None:
    customers = SqlCustomerRepository(seeded)
    customer = customers.find_by_phone("0550 12 34 01")
    assert customer is not None and customer.id == "C001"
    assert customers.find_by_phone("0000") is None


@pytest.mark.integration
def test_schema_initialization_is_idempotent(database: Database) -> None:
    database.initialize()
    database.initialize()
    with database.connect() as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
    assert {"products", "orders", "sessions", "turns"} <= tables
