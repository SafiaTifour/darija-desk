"""Shop pack validation and atomic import."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import SqlProductRepository, SqlShopRepository
from darijadesk.domain.errors import PackValidationError
from darijadesk.shop_pack.importer import compute_pack_hash, import_pack
from support import CLOTHING_PACK_DIR, FIXED_NOW, PACK_DIR


def _copy_pack(tmp_path: Path, source: Path = PACK_DIR) -> Path:
    target = tmp_path / "pack"
    shutil.copytree(source, target)
    return target


def _replace_row(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert old in text
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


@pytest.mark.integration
def test_imports_the_electronics_pack(database: Database) -> None:
    summary = import_pack(database, PACK_DIR, now=FIXED_NOW)
    assert summary.products == 24
    assert summary.faq_entries == 15
    assert summary.delivery_zones == 21
    assert summary.skipped_invalid is False
    assert len(summary.pack_hash) == 64
    assert SqlShopRepository(database).get_meta("shop_name") == "Nour Électronique"
    assert SqlProductRepository(database).search("telephone")


@pytest.mark.integration
def test_imports_a_different_pack_without_code_change(database: Database) -> None:
    summary = import_pack(database, CLOTHING_PACK_DIR, now=FIXED_NOW)
    assert summary.products == 12
    assert SqlShopRepository(database).get_meta("shop_name") == "Atelier Kabyle"
    results = SqlProductRepository(database).search("robe")
    assert results and results[0].id == "K001"


@pytest.mark.integration
def test_strict_import_rejects_invalid_rows_and_leaves_the_database_untouched(
    database: Database, tmp_path: Path
) -> None:
    pack = _copy_pack(tmp_path)
    _replace_row(pack / "products.csv", "phones,", "weapons,")

    with pytest.raises(PackValidationError) as exc_info:
        import_pack(database, pack, now=FIXED_NOW)
    assert any("not allowed" in issue for issue in exc_info.value.issues)

    with database.connect() as connection:
        products = connection.execute("SELECT COUNT(*) AS n FROM products").fetchone()
        meta = connection.execute("SELECT COUNT(*) AS n FROM shop_meta").fetchone()
    assert products["n"] == 0
    assert meta["n"] == 0


@pytest.mark.integration
def test_skip_invalid_imports_valid_rows_and_writes_a_report(
    database: Database, tmp_path: Path
) -> None:
    pack = _copy_pack(tmp_path)
    _replace_row(pack / "products.csv", "phones,", "weapons,")
    report = tmp_path / "report.json"

    summary = import_pack(database, pack, now=FIXED_NOW, skip_invalid=True, report_path=report)
    assert summary.products == 23
    assert summary.skipped_invalid is True
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["imported"] is True
    assert len(payload["rejected"]) == 1
    assert payload["rejected"][0]["location"] == "products.csv:2"
    assert "not allowed" in payload["rejected"][0]["reason"]


@pytest.mark.integration
def test_rejects_duplicate_ids(database: Database, tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    lines = (pack / "products.csv").read_text(encoding="utf-8").splitlines()
    duplicate = lines[1].replace("P001", "P002", 1)
    (pack / "products.csv").write_text(
        "\n".join([lines[0], lines[1], duplicate, *lines[2:]]) + "\n", encoding="utf-8"
    )
    with pytest.raises(PackValidationError) as exc_info:
        import_pack(database, pack, now=FIXED_NOW)
    assert any("duplicate product id" in issue for issue in exc_info.value.issues)


@pytest.mark.integration
def test_rejects_control_and_zero_width_characters(database: Database, tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    _replace_row(pack / "products.csv", "P001,", "P001\u200b,")
    with pytest.raises(PackValidationError) as exc_info:
        import_pack(database, pack, now=FIXED_NOW)
    assert any("control or zero-width" in issue for issue in exc_info.value.issues)


@pytest.mark.integration
def test_rejects_oversized_description(database: Database, tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    lines = (pack / "products.csv").read_text(encoding="utf-8").splitlines()
    fields = lines[1].split(",")
    fields[-1] = "x" * 601
    (pack / "products.csv").write_text(
        "\n".join([lines[0], ",".join(fields), *lines[2:]]) + "\n", encoding="utf-8"
    )
    with pytest.raises(PackValidationError) as exc_info:
        import_pack(database, pack, now=FIXED_NOW)
    assert exc_info.value.issues


@pytest.mark.integration
def test_rejects_a_policy_over_eight_kilobytes(database: Database, tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    (pack / "policies" / "payment.md").write_text("x" * 9000, encoding="utf-8")
    with pytest.raises(PackValidationError) as exc_info:
        import_pack(database, pack, now=FIXED_NOW)
    assert any("exceeds" in issue for issue in exc_info.value.issues)


@pytest.mark.integration
def test_import_replaces_shop_data_but_keeps_customers_and_orders(seeded: Database) -> None:
    with seeded.connect() as connection:
        customers = connection.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"]
        orders = connection.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"]

    import_pack(seeded, CLOTHING_PACK_DIR, now=FIXED_NOW)

    with seeded.connect() as connection:
        assert (
            connection.execute("SELECT COUNT(*) AS n FROM customers").fetchone()["n"] == customers
        )
        assert connection.execute("SELECT COUNT(*) AS n FROM orders").fetchone()["n"] == orders
    assert SqlShopRepository(seeded).get_meta("shop_name") == "Atelier Kabyle"
    assert SqlProductRepository(seeded).get("P001") is None
    assert SqlProductRepository(seeded).get("K001") is not None


@pytest.mark.integration
def test_deliveries_file_is_optional(database: Database, tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path, CLOTHING_PACK_DIR)
    (pack / "deliveries.csv").unlink()
    summary = import_pack(database, pack, now=FIXED_NOW)
    assert summary.delivery_zones == 1


def test_pack_hash_ignores_line_endings_and_trailing_spaces(tmp_path: Path) -> None:
    pack = _copy_pack(tmp_path)
    first = compute_pack_hash(pack)
    path = pack / "shop.yaml"
    text = path.read_text(encoding="utf-8")
    path.write_bytes(text.replace("\n", "   \r\n").encode("utf-8"))
    assert compute_pack_hash(pack) == first
