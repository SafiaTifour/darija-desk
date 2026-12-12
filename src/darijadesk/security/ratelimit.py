"""Per-session minute bucket and daily message cap."""

from __future__ import annotations

import threading
from collections import deque
from datetime import datetime, timedelta

from darijadesk.domain.models import FrozenModel
from darijadesk.domain.ports import Clock

WINDOW = timedelta(minutes=1)


class RateDecision(FrozenModel):
    """Whether the message may proceed, and why not."""

    allowed: bool
    reason: str = ""
    minute_count: int = 0


class RateLimiter:
    """In-memory sliding window; the daily counter comes from the session row."""

    def __init__(
        self,
        clock: Clock,
        *,
        per_minute: int = 10,
        per_day: int = 100,
    ) -> None:
        self._clock = clock
        self._per_minute = per_minute
        self._per_day = per_day
        self._lock = threading.Lock()
        self._events: dict[str, deque[datetime]] = {}

    def check(self, session_hash: str, messages_today: int) -> RateDecision:
        """Consume one slot when allowed; callers persist the daily count."""
        with self._lock:
            if messages_today >= self._per_day:
                return RateDecision(allowed=False, reason="day")
            now = self._clock.now()
            window = self._events.setdefault(session_hash, deque())
            while window and now - window[0] >= WINDOW:
                window.popleft()
            if len(window) >= self._per_minute:
                return RateDecision(allowed=False, reason="minute", minute_count=len(window))
            window.append(now)
            return RateDecision(allowed=True, minute_count=len(window))
