"""Clock behaviour."""

from datetime import UTC

import pytest

from darijadesk.clock import SystemClock


@pytest.mark.unit
def test_system_clock_returns_utc() -> None:
    now = SystemClock().now()
    assert now.tzinfo is UTC
