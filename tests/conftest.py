"""Shared fixtures for the test suites."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.seed import seed_database

REPO_ROOT = Path(__file__).resolve().parents[1]
PACK_DIR = REPO_ROOT / "shops" / "sample-electronics"
FIXED_NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "test.db")
    db.initialize()
    return db


@pytest.fixture
def seeded(database: Database) -> Database:
    seed_database(database, PACK_DIR, now=FIXED_NOW)
    return database
