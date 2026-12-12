"""Structured turn logging carries the trace id."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
import structlog
from structlog.testing import capture_logs

from darijadesk.domain.models import Turn
from darijadesk.observability.logging import configure_logging, log_turn


def _turn() -> Turn:
    return Turn(
        trace_id="t" * 32,
        ts=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        session_hash="a" * 64,
        prompt_version="1.0.0",
        prompt_sha256="b" * 64,
        shop_pack_hash="c" * 64,
        model="test-model",
        outcome="resolved",
        tokens_in=1,
        tokens_out=2,
        guardrail_events=("injection:jailbreak",),
    )


@pytest.mark.unit
def test_log_turn_carries_the_trace_id() -> None:
    turn = _turn()
    with capture_logs() as logs:
        log_turn(turn)
    assert logs[0]["event"] == "turn"
    assert logs[0]["trace_id"] == turn.trace_id
    assert logs[0]["guardrail_events"] == ["injection:jailbreak"]
    assert logs[0]["outcome"] == "resolved"


@pytest.mark.unit
def test_configure_logging_emits_json(capsys: pytest.CaptureFixture[str]) -> None:
    configure_logging()
    structlog.get_logger("test").info("hello", trace_id="trace-1")
    output = capsys.readouterr().out
    assert '"event": "hello"' in output
    assert '"trace_id": "trace-1"' in output
    configure_logging(json_logs=False)
