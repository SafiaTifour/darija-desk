"""Deterministic demo data: a shop pack plus synthetic customers and orders."""

from __future__ import annotations

import csv
import hashlib
import json
import random
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from darijadesk.adapters.storage.db import Database
from darijadesk.domain.models import FaqEntry, Product
from darijadesk.domain.text import normalize_text

SYNONYMS: dict[str, str] = {
    "telefoun": "phones",
    "tilifoun": "phones",
    "telifoun": "phones",
    "telephone": "phones",
    "portable": "phones",
    "هاتف": "phones",
    "تليفون": "phones",
    "hwayej": "clothing",
    "hwayj": "clothing",
    "libas": "clothing",
    "ملابس": "clothing",
    "casque": "accessories",
    "ecouteurs": "accessories",
    "chargeur": "accessories",
    "سماعات": "accessories",
    "شاحن": "accessories",
    "maison": "home",
    "dar": "home",
    "مطبخ": "home",
}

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


def compute_pack_hash(pack_dir: Path) -> str:
    """Hash every file of a shop pack so imports are comparable."""
    digest = hashlib.sha256()
    for path in sorted(pack_dir.rglob("*")):
        if not path.is_file():
            continue
        digest.update(path.relative_to(pack_dir).as_posix().encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def _yaml_mapping(path: Path) -> dict[str, Any]:
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"{path} must contain a mapping")
    return raw


def _read_products(path: Path) -> list[Product]:
    products: list[Product] = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            products.append(
                Product(
                    id=row["id"].strip(),
                    name_fr=row["name_fr"].strip(),
                    name_ar=row["name_ar"].strip(),
                    category=row["category"].strip(),
                    price_dzd=int(row["price_dzd"]),
                    stock=int(row["stock"]),
                    description=row["description"].strip(),
                )
            )
    return products


def _read_deliveries(path: Path) -> list[tuple[str, str, int, int]]:
    rows: list[tuple[str, str, int, int]] = []
    with path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            rows.append(
                (
                    normalize_text(row["wilaya"]),
                    row["zone"].strip(),
                    int(row["fee_dzd"]),
                    int(row["eta_days"]),
                )
            )
    return rows


def _read_faq(path: Path) -> list[FaqEntry]:
    raw: Any = yaml.safe_load(path.read_text(encoding="utf-8")) or []
    if not isinstance(raw, list):
        raise ValueError(f"{path} must contain a list")
    entries: list[FaqEntry] = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError(f"{path} entries must be mappings")
        entries.append(
            FaqEntry(
                id=str(item["id"]),
                question=str(item["question"]),
                answer=str(item["answer"]),
            )
        )
    return entries


def _shop_detail_entries(shop: dict[str, Any]) -> list[FaqEntry]:
    wilayas = ", ".join(str(w) for w in shop.get("wilayas_served", []))
    return [
        FaqEntry(
            id="shop:hours",
            question="Quels sont les horaires d'ouverture ?",
            answer=str(shop["hours"]),
        ),
        FaqEntry(
            id="shop:contact",
            question="Comment contacter la boutique ?",
            answer=str(shop["contact"]),
        ),
        FaqEntry(
            id="shop:delivery",
            question="Quelles wilayas livrez-vous ?",
            answer=f"Wilayas desservies : {wilayas}",
        ),
    ]


def _build_orders(
    products: list[Product], now: datetime, random_seed: int
) -> list[tuple[str, str, str, str, int, str, str]]:
    rng = random.Random(random_seed)  # nosec B311 - deterministic synthetic data, not crypto
    orders: list[tuple[str, str, str, str, int, str, str]] = []
    for number in range(1, 51):
        customer_id = CUSTOMERS[rng.randrange(len(CUSTOMERS))][0]
        chosen = rng.sample(products, k=rng.randint(1, 3))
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
        "DELETE FROM products_fts",
        "DELETE FROM orders",
        "DELETE FROM products",
        "DELETE FROM customers",
        "DELETE FROM delivery_zones",
        "DELETE FROM faq_fts",
        "DELETE FROM faq",
        "DELETE FROM synonyms",
        "DELETE FROM shop_meta",
        "DELETE FROM sessions",
        "DELETE FROM messages",
        "DELETE FROM handoffs",
        "DELETE FROM flags",
        "DELETE FROM processed_updates",
        "DELETE FROM turns",
    )
    for statement in statements:
        connection.execute(statement)


def _write_shop(
    connection: sqlite3.Connection,
    pack_dir: Path,
    shop: dict[str, Any],
    now: datetime,
) -> None:
    default = shop.get("default_delivery") or {"zone": "C", "fee_dzd": 1200, "eta_days": 6}
    meta = {
        "pack_hash": compute_pack_hash(pack_dir),
        "pack_dir": str(pack_dir.resolve()),
        "imported_at": now.isoformat(),
        "shop_name": str(shop["name"]),
        "shop_hours": str(shop["hours"]),
        "shop_contact": str(shop["contact"]),
        "shop_tone": str(shop["tone_notes"]),
        "wilayas_served": json.dumps(shop.get("wilayas_served", []), ensure_ascii=False),
        "categories": json.dumps(shop.get("categories", []), ensure_ascii=False),
        "default_delivery": json.dumps(default, ensure_ascii=False, sort_keys=True),
    }
    connection.executemany("INSERT INTO shop_meta (key, value) VALUES (?, ?)", list(meta.items()))
    connection.execute(
        "INSERT INTO delivery_zones (wilaya, zone, fee_dzd, eta_days) VALUES ('default', ?, ?, ?)",
        (str(default["zone"]), int(default["fee_dzd"]), int(default["eta_days"])),
    )


def seed_database(
    database: Database,
    pack_dir: Path,
    *,
    now: datetime | None = None,
    random_seed: int = 42,
) -> SeedSummary:
    """Replace the database contents with the demo shop pack and synthetic data."""
    timestamp = now or datetime.now(UTC)
    shop = _yaml_mapping(pack_dir / "shop.yaml")
    faq = _read_faq(pack_dir / "faq.yaml") + _shop_detail_entries(shop)
    products = _read_products(pack_dir / "products.csv")
    deliveries = _read_deliveries(pack_dir / "deliveries.csv")
    orders = _build_orders(products, timestamp, random_seed)

    with database.transaction() as connection:
        _clear(connection)
        _write_shop(connection, pack_dir, shop, timestamp)
        connection.executemany(
            "INSERT INTO delivery_zones (wilaya, zone, fee_dzd, eta_days) VALUES (?, ?, ?, ?)",
            deliveries,
        )
        connection.executemany(
            "INSERT INTO customers (id, name, phone) VALUES (?, ?, ?)", CUSTOMERS
        )
        connection.executemany(
            """
            INSERT INTO products (id, name_fr, name_ar, category, price_dzd, stock, description)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    product.id,
                    product.name_fr,
                    product.name_ar,
                    product.category,
                    product.price_dzd,
                    product.stock,
                    product.description,
                )
                for product in products
            ],
        )
        connection.executemany(
            "INSERT INTO products_fts (id, text) VALUES (?, ?)",
            [
                (
                    product.id,
                    normalize_text(
                        f"{product.name_fr} {product.name_ar} "
                        f"{product.description} {product.category}"
                    ),
                )
                for product in products
            ],
        )
        connection.executemany(
            "INSERT INTO orders (id, customer_id, status, items_json, total_dzd, "
            "tracking_note, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            orders,
        )
        connection.executemany(
            "INSERT INTO faq (id, question, answer, tags) VALUES (?, ?, ?, '')",
            [(entry.id, entry.question, entry.answer) for entry in faq],
        )
        connection.executemany(
            "INSERT INTO faq_fts (id, text) VALUES (?, ?)",
            [(entry.id, normalize_text(f"{entry.question} {entry.answer}")) for entry in faq],
        )
        connection.executemany(
            "INSERT INTO synonyms (term, category) VALUES (?, ?)",
            [(normalize_text(term), category) for term, category in SYNONYMS.items()],
        )
        connection.execute("INSERT INTO flags (name, value) VALUES ('kill_switch', 'false')")

    return SeedSummary(
        products=len(products),
        customers=len(CUSTOMERS),
        orders=len(orders),
        faq_entries=len(faq),
        delivery_zones=len(deliveries) + 1,
    )
