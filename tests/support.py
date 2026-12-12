"""Shared test helpers."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_DIR = REPO_ROOT / "tests" / "fixtures"
PACK_DIR = REPO_ROOT / "shops" / "sample-electronics"
CLOTHING_PACK_DIR = REPO_ROOT / "shops" / "sample-clothing"
POISONED_PACK_DIR = REPO_ROOT / "tests" / "fixtures" / "poisoned-pack"
FIXED_NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


class MutableClock:
    """Clock tests can move forward."""

    def __init__(self, now: datetime) -> None:
        self._now = now

    def now(self) -> datetime:
        return self._now

    def advance(self, **delta: float) -> None:
        self._now += timedelta(**delta)
