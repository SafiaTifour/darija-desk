"""Shared fixtures for the test suites."""

from __future__ import annotations

from pathlib import Path

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.seed import seed_database
from support import FIXED_NOW, PACK_DIR, MutableClock


@pytest.fixture
def clock() -> MutableClock:
    return MutableClock(FIXED_NOW)


@pytest.fixture
def database(tmp_path: Path) -> Database:
    db = Database(tmp_path / "test.db")
    db.initialize()
    return db


@pytest.fixture
def seeded(database: Database) -> Database:
    seed_database(database, PACK_DIR, now=FIXED_NOW)
    return database
