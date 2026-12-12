"""CLI smoke tests for seed and import-shop."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from darijadesk.adapters.storage.db import Database
from darijadesk.cli import app
from support import CLOTHING_PACK_DIR, PACK_DIR

runner = CliRunner()


@pytest.mark.integration
def test_seed_command(tmp_path: Path) -> None:
    database = tmp_path / "seed.db"
    result = runner.invoke(
        app, ["seed", "--pack", str(CLOTHING_PACK_DIR), "--database", str(database)]
    )
    assert result.exit_code == 0
    assert "seeded 12 products, 50 orders" in result.output
    assert database.is_file()


@pytest.mark.integration
def test_import_shop_command(tmp_path: Path) -> None:
    database = tmp_path / "shop.db"
    result = runner.invoke(
        app, ["import-shop", str(CLOTHING_PACK_DIR), "--database", str(database)]
    )
    assert result.exit_code == 0
    assert "imported 12 products" in result.output


@pytest.mark.integration
def test_import_shop_reports_validation_failures(tmp_path: Path) -> None:
    pack = tmp_path / "pack"
    shutil.copytree(PACK_DIR, pack)
    products = pack / "products.csv"
    products.write_text(
        products.read_text(encoding="utf-8").replace("phones,", "weapons,", 1), encoding="utf-8"
    )
    database = tmp_path / "bad.db"
    result = runner.invoke(app, ["import-shop", str(pack), "--database", str(database)])
    assert result.exit_code == 1
    assert "not allowed" in result.output


@pytest.mark.integration
def test_import_shop_skip_invalid_writes_report(tmp_path: Path) -> None:
    pack = tmp_path / "pack"
    shutil.copytree(PACK_DIR, pack)
    products = pack / "products.csv"
    products.write_text(
        products.read_text(encoding="utf-8").replace("phones,", "weapons,", 1), encoding="utf-8"
    )
    report = tmp_path / "report.json"
    result = runner.invoke(
        app,
        [
            "import-shop",
            str(pack),
            "--skip-invalid",
            "--report",
            str(report),
            "--database",
            str(tmp_path / "skip.db"),
        ],
    )
    assert result.exit_code == 0
    assert "imported 23 products" in result.output
    assert report.is_file()
    assert Database(tmp_path / "skip.db").path.is_file()
