"""Atomic, strict import of a validated shop pack."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from darijadesk.adapters.storage.db import Database
from darijadesk.domain.errors import PackValidationError
from darijadesk.domain.text import normalize_text
from darijadesk.shop_pack.schema import FaqItem, ProductRow, ShopYaml
from darijadesk.shop_pack.validate import PackIssue, ValidatedPack, load_pack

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
    "casual": "clothing",
    "casque": "accessories",
    "ecouteurs": "accessories",
    "chargeur": "accessories",
    "accessoire": "accessories",
    "accessoires": "accessories",
    "accessory": "accessories",
    "سماعات": "accessories",
    "شاحن": "accessories",
    "اكسسوارات": "accessories",
    "vetement": "clothing",
    "vetements": "clothing",
    "maison": "home",
    "dar": "home",
    "مطبخ": "home",
}


@dataclass(frozen=True)
class ImportSummary:
    """What an import wrote."""

    products: int
    faq_entries: int
    delivery_zones: int
    pack_hash: str
    issues: tuple[PackIssue, ...]
    skipped_invalid: bool


def compute_pack_hash(pack_dir: Path) -> str:
    """Hash normalized pack files so formatting-only edits do not change the version."""
    digest = hashlib.sha256()
    for path in sorted(pack_dir.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(pack_dir).as_posix()
        text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        normalized = "\n".join(line.rstrip() for line in text.split("\n")).strip() + "\n"
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(normalized.encode("utf-8"))
        digest.update(b"\0")
    return digest.hexdigest()


def _shop_detail_entries(shop: ShopYaml) -> list[tuple[str, str, str]]:
    wilayas = ", ".join(shop.wilayas_served)
    return [
        ("shop:hours", "Quels sont les horaires d'ouverture ?", shop.hours),
        ("shop:contact", "Comment contacter la boutique ?", shop.contact),
        ("shop:delivery", "Quelles wilayas livrez-vous ?", f"Wilayas desservies : {wilayas}"),
    ]


def _clear_shop(connection: sqlite3.Connection) -> None:
    statements = (
        "DELETE FROM products_fts",
        "DELETE FROM products",
        "DELETE FROM faq_fts",
        "DELETE FROM faq",
        "DELETE FROM delivery_zones",
        "DELETE FROM shop_meta",
        "DELETE FROM synonyms",
    )
    for statement in statements:
        connection.execute(statement)


def _write_meta(
    connection: sqlite3.Connection,
    pack: ValidatedPack,
    pack_dir: Path,
    now: datetime,
) -> None:
    shop = pack.shop
    meta = {
        "pack_hash": compute_pack_hash(pack_dir),
        "pack_dir": str(pack_dir.resolve()),
        "imported_at": now.isoformat(),
        "shop_name": shop.name,
        "shop_hours": shop.hours,
        "shop_contact": shop.contact,
        "shop_tone": shop.tone_notes,
        "wilayas_served": json.dumps(shop.wilayas_served, ensure_ascii=False),
        "categories": json.dumps(shop.categories, ensure_ascii=False),
        "default_delivery": json.dumps(
            shop.default_delivery.model_dump(), ensure_ascii=False, sort_keys=True
        ),
    }
    connection.executemany("INSERT INTO shop_meta (key, value) VALUES (?, ?)", list(meta.items()))
    default = shop.default_delivery
    connection.execute(
        "INSERT INTO delivery_zones (wilaya, zone, fee_dzd, eta_days) VALUES ('default', ?, ?, ?)",
        (default.zone, default.fee_dzd, default.eta_days),
    )


def _write_products(connection: sqlite3.Connection, products: list[ProductRow]) -> None:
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
                    f"{product.name_fr} {product.name_ar} {product.description} {product.category}"
                ),
            )
            for product in products
        ],
    )


def _write_faq(
    connection: sqlite3.Connection,
    faq: list[FaqItem],
    shop: ShopYaml,
) -> None:
    entries = [(entry.id, entry.question, entry.answer) for entry in faq]
    entries.extend(_shop_detail_entries(shop))
    connection.executemany(
        "INSERT INTO faq (id, question, answer, tags) VALUES (?, ?, ?, '')", entries
    )
    connection.executemany(
        "INSERT INTO faq_fts (id, text) VALUES (?, ?)",
        [
            (entry_id, normalize_text(f"{question} {answer}"))
            for entry_id, question, answer in entries
        ],
    )


def apply_pack(
    connection: sqlite3.Connection,
    pack: ValidatedPack,
    pack_dir: Path,
    now: datetime,
) -> None:
    """Replace every shop-owned table from a validated pack."""
    _clear_shop(connection)
    _write_meta(connection, pack, pack_dir, now)
    _write_products(connection, pack.products)
    _write_faq(connection, pack.faq, pack.shop)
    connection.executemany(
        "INSERT INTO delivery_zones (wilaya, zone, fee_dzd, eta_days) VALUES (?, ?, ?, ?)",
        [(row.wilaya, row.zone, row.fee_dzd, row.eta_days) for row in pack.deliveries],
    )
    connection.executemany(
        "INSERT INTO synonyms (term, category) VALUES (?, ?)",
        [(normalize_text(term), category) for term, category in SYNONYMS.items()],
    )


def write_report(path: Path, issues: tuple[PackIssue, ...]) -> None:
    """Write every rejected row and its reason to a JSON report."""
    payload = {
        "imported": True,
        "rejected": [{"location": issue.location, "reason": issue.reason} for issue in issues],
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def import_pack(
    database: Database,
    pack_dir: Path,
    *,
    now: datetime | None = None,
    skip_invalid: bool = False,
    report_path: Path | None = None,
) -> ImportSummary:
    """Validate the whole pack, then replace shop data in one transaction."""
    timestamp = now or datetime.now(UTC)
    load = load_pack(pack_dir)
    if load.pack is None:
        raise PackValidationError([f"{issue.location}: {issue.reason}" for issue in load.issues])
    issues = tuple(load.issues)
    if issues and not skip_invalid:
        raise PackValidationError([f"{issue.location}: {issue.reason}" for issue in issues])

    with database.transaction() as connection:
        apply_pack(connection, load.pack, pack_dir, timestamp)

    if issues:
        write_report(report_path or Path("import_report.json"), issues)

    return ImportSummary(
        products=len(load.pack.products),
        faq_entries=len(load.pack.faq) + 3,
        delivery_zones=len(load.pack.deliveries) + 1,
        pack_hash=compute_pack_hash(pack_dir),
        issues=issues,
        skipped_invalid=bool(issues),
    )
