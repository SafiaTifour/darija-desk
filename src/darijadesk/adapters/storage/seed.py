"""Deterministic demo data: a validated shop pack plus synthetic customers and orders."""

from __future__ import annotations

import json
import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from darijadesk.adapters.storage.db import Database
from darijadesk.domain.errors import PackValidationError
from darijadesk.domain.models import Product
from darijadesk.shop_pack.importer import apply_pack
from darijadesk.shop_pack.schema import ProductRow
from darijadesk.shop_pack.validate import ValidatedPack, load_pack

CUSTOMERS: tuple[tuple[str, str, str], ...] = (
    ("C001", "Amine Bensalem", "0550123401"),
    ("C002", "Lina Cherif", "0550123402"),
    ("C003", "Yacine Merabet", "0550123403"),
    ("C004", "Nadia Saidi", "0550123404"),
    ("C005", "Karim Belkacem", "0550123405"),
    ("C006", "Sara Haddad", "0550123406"),
    ("C007", "Mehdi Bouzid", "0550123407"),
    ("C008", "Imane Rahmani", "0550123408"),
    ("C009", "Sofiane Zerrouki", "0550123409"),
    ("C010", "Meriem Lounis", "0550123410"),
)

ORDER_STATUSES = ("pending", "confirmed", "shipped", "delivered", "returned")
ORDER_WEIGHTS = (5, 10, 10, 20, 5)


@dataclass(frozen=True)
class SeedSummary:
    """Counts written by a seed run."""

    products: int
    customers: int
    orders: int
    faq_entries: int
    delivery_zones: int


def _build_orders(
    products: list[Product], now: datetime, random_seed: int
) -> list[tuple[str, str, str, str, int, str, str]]:
    rng = random.Random(random_seed)  # nosec B311 - deterministic synthetic data
    orders: list[tuple[str, str, str, str, int, str, str]] = []
    for number in range(1, 51):
        customer_id = CUSTOMERS[rng.randrange(len(CUSTOMERS))][0]
        chosen = rng.sample(products, k=min(len(products), rng.randint(1, 3)))
        items: list[dict[str, str | int]] = []
        total = 0
        for product in chosen:
            quantity = rng.randint(1, 2)
            items.append(
                {
                    "product_id": product.id,
                    "name": product.name_fr,
                    "quantity": quantity,
                    "unit_price_dzd": product.price_dzd,
                }
            )
            total += quantity * product.price_dzd
        status = rng.choices(ORDER_STATUSES, weights=ORDER_WEIGHTS, k=1)[0]
        tracking = (
            f"Suivi Yalidine YAL-{rng.randint(100000, 999999)}"
            if status in {"shipped", "delivered"}
            else ""
        )
        created_at = now - timedelta(days=rng.randint(0, 60), minutes=rng.randint(0, 24 * 60))
        orders.append(
            (
                f"ORD-{number:04d}",
                customer_id,
                status,
                json.dumps(items, ensure_ascii=False, sort_keys=True),
                total,
                tracking,
                created_at.isoformat(),
            )
        )
    return orders


def _clear(connection: sqlite3.Connection) -> None:
    statements = (
        "DELETE FROM turns",
        "DELETE FROM processed_updates",
        "DELETE FROM flags",
        "DELETE FROM handoffs",
        "DELETE FROM messages",
        "DELETE FROM sessions",
        "DELETE FROM orders",
        "DELETE FROM customers",
    )
    for statement in statements:
        connection.execute(statement)


def seed_database(
    database: Database,
    pack_dir: Path,
    *,
    now: datetime | None = None,
    random_seed: int = 42,
) -> SeedSummary:
    """Replace the database contents with a validated pack and synthetic data."""
    timestamp = now or datetime.now(UTC)
    load = load_pack(pack_dir)
    if load.pack is None or load.issues:
        raise PackValidationError([f"{issue.location}: {issue.reason}" for issue in load.issues])
    pack = load.pack
    products = _products(pack.products)
    orders = _build_orders(products, timestamp, random_seed)
    _write(database, pack, pack_dir, timestamp, orders)
    return SeedSummary(
        products=len(pack.products),
        customers=len(CUSTOMERS),
        orders=len(orders),
        faq_entries=len(pack.faq) + 3,
        delivery_zones=len(pack.deliveries) + 1,
    )


def _products(rows: list[ProductRow]) -> list[Product]:
    return [
        Product(
            id=row.id,
            name_fr=row.name_fr,
            name_ar=row.name_ar,
            category=row.category,
            price_dzd=row.price_dzd,
            stock=row.stock,
            description=row.description,
        )
        for row in rows
    ]


def _write(
    database: Database,
    pack: ValidatedPack,
    pack_dir: Path,
    timestamp: datetime,
    orders: list[tuple[str, str, str, str, int, str, str]],
) -> None:
    with database.transaction() as connection:
        _clear(connection)
        apply_pack(connection, pack, pack_dir, timestamp)
        connection.executemany(
            "INSERT INTO customers (id, name, phone) VALUES (?, ?, ?)", CUSTOMERS
        )
        connection.executemany(
            "INSERT INTO orders (id, customer_id, status, items_json, total_dzd, "
            "tracking_note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            orders,
        )
        connection.execute("INSERT INTO flags (name, value) VALUES ('kill_switch', 'false')")
