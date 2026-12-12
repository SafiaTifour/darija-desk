"""Consecutive-failure circuit breaker for the model provider."""

from __future__ import annotations

import threading
from enum import StrEnum

from darijadesk.domain.ports import Clock


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    """Open after a burst of failures, then probe one call before closing."""

    def __init__(
        self,
        clock: Clock,
        *,
        failure_threshold: int = 5,
        reset_seconds: float = 60.0,
    ) -> None:
        self._clock = clock
        self._threshold = failure_threshold
        self._reset_seconds = reset_seconds
        self._lock = threading.Lock()
        self._state = BreakerState.CLOSED
        self._failures = 0
        self._opened_at = clock.now()
        self._probe_in_flight = False

    @property
    def state(self) -> BreakerState:
        """Return the current state without side effects."""
        with self._lock:
            self._refresh()
            return self._state

    @property
    def failures(self) -> int:
        """Return the current consecutive failure count."""
        with self._lock:
            return self._failures

    def allow(self) -> bool:
        """Return whether one call may proceed now."""
        with self._lock:
            self._refresh()
            if self._state is BreakerState.OPEN:
                return False
            if self._state is BreakerState.HALF_OPEN:
                if self._probe_in_flight:
                    return False
                self._probe_in_flight = True
            return True

    def record_success(self) -> None:
        """Close the breaker after a successful call."""
        with self._lock:
            self._state = BreakerState.CLOSED
            self._failures = 0
            self._probe_in_flight = False

    def record_failure(self) -> None:
        """Count a failure and possibly open the breaker."""
        with self._lock:
            if self._state is BreakerState.HALF_OPEN:
                self._trip()
                return
            self._failures += 1
            if self._failures >= self._threshold:
                self._trip()

    def _trip(self) -> None:
        self._state = BreakerState.OPEN
        self._opened_at = self._clock.now()
        self._probe_in_flight = False

    def _refresh(self) -> None:
        if self._state is not BreakerState.OPEN:
            return
        elapsed = (self._clock.now() - self._opened_at).total_seconds()
        if elapsed >= self._reset_seconds:
            self._state = BreakerState.HALF_OPEN
            self._probe_in_flight = False
