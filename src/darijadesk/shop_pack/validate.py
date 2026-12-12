"""Load and validate a shop pack before any database write."""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from pydantic import ValidationError

from darijadesk.domain.text import normalize_text
from darijadesk.shop_pack.schema import (
    POLICY_CONTROL,
    DeliveryRow,
    FaqItem,
    ProductRow,
    ShopYaml,
)

MAX_FILE_BYTES = 1024 * 1024
MAX_POLICY_BYTES = 8 * 1024
MAX_PRODUCTS = 500
MAX_FAQ = 200
POLICY_NAMES = ("returns", "delivery", "payment")

PRODUCT_COLUMNS = ("id", "name_fr", "name_ar", "category", "price_dzd", "stock", "description")
DELIVERY_COLUMNS = ("wilaya", "zone", "fee_dzd", "eta_days")


@dataclass(frozen=True)
class PackIssue:
    """One rejected file, row or field with a human-readable reason."""

    location: str
    reason: str


@dataclass
class ValidatedPack:
    """Pack content that passed validation; invalid rows are absent."""

    shop: ShopYaml
    products: list[ProductRow] = field(default_factory=list)
    faq: list[FaqItem] = field(default_factory=list)
    deliveries: list[DeliveryRow] = field(default_factory=list)


@dataclass
class PackLoad:
    """Result of validation: the usable pack, if any, plus every issue."""

    pack: ValidatedPack | None
    issues: list[PackIssue]

    @property
    def ok(self) -> bool:
        """Whether the pack can be imported strictly."""
        return self.pack is not None and not self.issues


def _reason(exc: ValidationError) -> str:
    first = exc.errors()[0]
    location = ".".join(str(part) for part in first["loc"])
    return f"{location}: {first['msg']}"


def _file_size_issue(path: Path, limit: int) -> PackIssue | None:
    if not path.is_file():
        return PackIssue(path.name, "file is missing")
    if path.stat().st_size > limit:
        return PackIssue(path.name, f"file exceeds {limit} bytes")
    return None


def _load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _shop(load: PackLoad, path: Path) -> ShopYaml | None:
    issue = _file_size_issue(path, MAX_FILE_BYTES)
    if issue is not None:
        load.issues.append(issue)
        return None
    raw: Any = _load_yaml(path)
    if not isinstance(raw, dict):
        load.issues.append(PackIssue("shop.yaml", "must contain a mapping"))
        return None
    try:
        return ShopYaml.model_validate(raw)
    except ValidationError as exc:
        load.issues.append(PackIssue("shop.yaml", _reason(exc)))
        return None


def _read_rows(path: Path, columns: tuple[str, ...], load: PackLoad) -> list[dict[str, str]]:
    issue = _file_size_issue(path, MAX_FILE_BYTES)
    if issue is not None:
        load.issues.append(issue)
        return []
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or any(name not in reader.fieldnames for name in columns):
            load.issues.append(PackIssue(path.name, f"columns must include {', '.join(columns)}"))
            return []
        return [dict(row) for row in reader]


def _products(path: Path, shop: ShopYaml, load: PackLoad) -> list[ProductRow]:
    rows = _read_rows(path, PRODUCT_COLUMNS, load)
    accepted: list[ProductRow] = []
    seen: set[str] = set()
    for number, row in enumerate(rows, start=2):
        if len(accepted) >= MAX_PRODUCTS:
            load.issues.append(PackIssue(f"products.csv:{number}", "more than 500 products"))
            break
        try:
            product = ProductRow.model_validate(row)
        except ValidationError as exc:
            load.issues.append(PackIssue(f"products.csv:{number}", _reason(exc)))
            continue
        if product.category not in shop.categories:
            load.issues.append(
                PackIssue(f"products.csv:{number}", f"category {product.category!r} not allowed")
            )
            continue
        if product.id in seen:
            load.issues.append(PackIssue(f"products.csv:{number}", "duplicate product id"))
            continue
        seen.add(product.id)
        accepted.append(product)
    return accepted


def _faq(path: Path, load: PackLoad) -> list[FaqItem]:
    issue = _file_size_issue(path, MAX_FILE_BYTES)
    if issue is not None:
        load.issues.append(issue)
        return []
    raw: Any = _load_yaml(path)
    if not isinstance(raw, list):
        load.issues.append(PackIssue("faq.yaml", "must contain a list"))
        return []
    accepted: list[FaqItem] = []
    seen: set[str] = set()
    for number, item in enumerate(raw, start=1):
        if len(accepted) >= MAX_FAQ:
            load.issues.append(PackIssue(f"faq.yaml:{number}", "more than 200 FAQ entries"))
            break
        try:
            entry = FaqItem.model_validate(item)
        except ValidationError as exc:
            load.issues.append(PackIssue(f"faq.yaml:{number}", _reason(exc)))
            continue
        if entry.id in seen:
            load.issues.append(PackIssue(f"faq.yaml:{number}", "duplicate FAQ id"))
            continue
        seen.add(entry.id)
        accepted.append(entry)
    return accepted


def _deliveries(path: Path, load: PackLoad) -> list[DeliveryRow]:
    if not path.is_file():
        return []
    rows = _read_rows(path, DELIVERY_COLUMNS, load)
    accepted: list[DeliveryRow] = []
    seen: set[str] = set()
    for number, row in enumerate(rows, start=2):
        try:
            delivery = DeliveryRow.model_validate(row)
        except ValidationError as exc:
            load.issues.append(PackIssue(f"deliveries.csv:{number}", _reason(exc)))
            continue
        wilaya = normalize_text(delivery.wilaya)
        if not wilaya:
            load.issues.append(PackIssue(f"deliveries.csv:{number}", "empty wilaya"))
            continue
        if wilaya in seen or wilaya == "default":
            load.issues.append(PackIssue(f"deliveries.csv:{number}", "duplicate wilaya"))
            continue
        seen.add(wilaya)
        accepted.append(delivery.model_copy(update={"wilaya": wilaya}))
    return accepted


def _policies(pack_dir: Path, load: PackLoad) -> None:
    for topic in POLICY_NAMES:
        path = pack_dir / "policies" / f"{topic}.md"
        issue = _file_size_issue(path, MAX_POLICY_BYTES)
        if issue is not None:
            load.issues.append(PackIssue(f"policies/{topic}.md", issue.reason))
            continue
        if POLICY_CONTROL.search(path.read_text(encoding="utf-8")):
            load.issues.append(
                PackIssue(f"policies/{topic}.md", "control or zero-width characters found")
            )


def load_pack(pack_dir: Path) -> PackLoad:
    """Read every pack file, collecting issues row by row."""
    load = PackLoad(pack=None, issues=[])
    if not pack_dir.is_dir():
        load.issues.append(PackIssue(str(pack_dir), "pack directory is missing"))
        return load

    shop = _shop(load, pack_dir / "shop.yaml")
    if shop is None:
        return load

    _policies(pack_dir, load)
    pack = ValidatedPack(
        shop=shop,
        products=_products(pack_dir / "products.csv", shop, load),
        faq=_faq(pack_dir / "faq.yaml", load),
        deliveries=_deliveries(pack_dir / "deliveries.csv", load),
    )
    load.pack = pack
    return load
