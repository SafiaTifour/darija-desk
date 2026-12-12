"""Conversation token budget and a UTC daily spend cap."""

from __future__ import annotations

import threading
from datetime import date

from darijadesk.domain.ports import Clock


class BudgetGuard:
    """Track the current turn's allowance and shadow spend for the day."""

    def __init__(
        self,
        clock: Clock,
        *,
        conversation_tokens: int = 20_000,
        daily_usd: float = 1.0,
    ) -> None:
        self._clock = clock
        self._conversation_tokens = conversation_tokens
        self._daily_usd = daily_usd
        self._lock = threading.Lock()
        self._day: date = clock.now().date()
        self._spent = 0.0

    def conversation_allows(self, tokens_used: int, estimated: int = 0) -> bool:
        """Return whether one more call fits the per-conversation budget."""
        return tokens_used + estimated < self._conversation_tokens

    def daily_allows(self) -> bool:
        """Return whether the global spend cap still has room."""
        with self._lock:
            self._refresh()
            return self._spent < self._daily_usd

    def spend(self, usd: float) -> float:
        """Add shadow cost and return the UTC-day total."""
        with self._lock:
            self._refresh()
            self._spent += max(0.0, usd)
            return self._spent

    def spent_today(self) -> float:
        """Return the accumulated shadow spend for the UTC day."""
        with self._lock:
            self._refresh()
            return self._spent

    def _refresh(self) -> None:
        today = self._clock.now().date()
        if today != self._day:
            self._day = today
            self._spent = 0.0
