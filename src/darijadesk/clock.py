"""Clock implementations."""

from __future__ import annotations

from datetime import UTC, datetime


class SystemClock:
    """Returns the current time in UTC."""

    def now(self) -> datetime:
        return datetime.now(UTC)
