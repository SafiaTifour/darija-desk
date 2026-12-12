"""Rate limit windows and budget accounting."""

from __future__ import annotations

import pytest

from darijadesk.security.budget import BudgetGuard
from darijadesk.security.ratelimit import RateLimiter
from support import FIXED_NOW, MutableClock


@pytest.mark.unit
def test_ten_messages_per_minute_then_block() -> None:
    clock = MutableClock(FIXED_NOW)
    limiter = RateLimiter(clock)
    for _ in range(10):
        assert limiter.check("s", messages_today=0).allowed is True
    blocked = limiter.check("s", messages_today=10)
    assert blocked.allowed is False
    assert blocked.reason == "minute"
    assert blocked.minute_count == 10


@pytest.mark.unit
def test_window_slides_after_a_minute() -> None:
    clock = MutableClock(FIXED_NOW)
    limiter = RateLimiter(clock)
    for _ in range(10):
        limiter.check("s", messages_today=10)
    clock.advance(seconds=61)
    assert limiter.check("s", messages_today=10).allowed is True


@pytest.mark.unit
def test_sessions_are_independent() -> None:
    clock = MutableClock(FIXED_NOW)
    limiter = RateLimiter(clock)
    for _ in range(10):
        limiter.check("a", messages_today=0)
    assert limiter.check("b", messages_today=0).allowed is True


@pytest.mark.unit
def test_daily_cap_is_enforced() -> None:
    limiter = RateLimiter(MutableClock(FIXED_NOW))
    decision = limiter.check("s", messages_today=100)
    assert decision.allowed is False
    assert decision.reason == "day"


@pytest.mark.unit
def test_conversation_token_budget() -> None:
    guard = BudgetGuard(MutableClock(FIXED_NOW), conversation_tokens=100)
    assert guard.conversation_allows(50, estimated=40) is True
    assert guard.conversation_allows(50, estimated=60) is False


@pytest.mark.unit
def test_daily_spend_cap_and_utc_reset() -> None:
    clock = MutableClock(FIXED_NOW)
    guard = BudgetGuard(clock, daily_usd=1.0)
    guard.spend(0.6)
    guard.spend(0.4)
    assert guard.daily_allows() is False
    clock.advance(days=1)
    assert guard.daily_allows() is True
    assert guard.spent_today() == 0.0
