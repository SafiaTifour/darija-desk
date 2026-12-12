"""Per-turn trace builder with timed, redacted steps."""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime

from darijadesk.domain.models import Turn, TurnStep
from darijadesk.security.redact import clean_text, redact_pii

MAX_ARGUMENT_CHARS = 500
LLM_STEP = "llm"
TOOL_STEP = "tool"


@dataclass
class Span:
    """Counters the caller fills while one step runs."""

    tokens_in: int = 0
    tokens_out: int = 0
    status: str = "ok"


class TraceBuilder:
    """Collect the steps of one turn and build its trace row."""

    def __init__(
        self,
        *,
        session_hash: str,
        ts: datetime,
        prompt_version: str,
        prompt_sha256: str,
        shop_pack_hash: str,
        model: str,
    ) -> None:
        self.trace_id = uuid.uuid4().hex
        self._session_hash = session_hash
        self._ts = ts
        self._prompt_version = prompt_version
        self._prompt_sha256 = prompt_sha256
        self._shop_pack_hash = shop_pack_hash
        self._model = model
        self._started = time.perf_counter()
        self._steps: list[TurnStep] = []
        self._flags: list[str] = []

    def flag(self, events: Sequence[str]) -> None:
        """Record guard events raised before the model runs."""
        self._flags.extend(events)

    @contextmanager
    def step(self, kind: str, name: str, arguments: str = "") -> Iterator[Span]:
        """Time one model or tool call; failures mark the step, then re-raise."""
        span = Span()
        started = time.perf_counter()
        try:
            yield span
        except BaseException:
            span.status = "error"
            raise
        finally:
            self._steps.append(
                TurnStep(
                    kind=kind,
                    name=name,
                    status=span.status,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    tokens_in=span.tokens_in,
                    tokens_out=span.tokens_out,
                    args_json=_arguments(arguments),
                )
            )

    def build(
        self,
        *,
        outcome: str,
        tokens_in: int,
        tokens_out: int,
        cost_usd: float,
        guard_events: Sequence[str],
        error: str | None = None,
    ) -> Turn:
        """Return the immutable trace row for this turn."""
        return Turn(
            trace_id=self.trace_id,
            ts=self._ts,
            session_hash=self._session_hash,
            prompt_version=self._prompt_version,
            prompt_sha256=self._prompt_sha256,
            shop_pack_hash=self._shop_pack_hash,
            model=self._model,
            outcome=outcome,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_usd=cost_usd,
            latency_ms=int((time.perf_counter() - self._started) * 1000),
            steps=tuple(self._steps),
            guardrail_events=tuple(dict.fromkeys([*self._flags, *guard_events])),
            error=error,
        )


def _arguments(raw: str) -> str:
    if not raw:
        return "{}"
    return redact_pii(clean_text(raw, MAX_ARGUMENT_CHARS))
