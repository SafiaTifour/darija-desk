"""Trace builder: timed steps with redacted arguments."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from darijadesk.observability.tracing import TraceBuilder

HASH = "a" * 64


def _builder() -> TraceBuilder:
    return TraceBuilder(
        session_hash=HASH,
        ts=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        prompt_version="1.0.0",
        prompt_sha256="b" * 64,
        shop_pack_hash="c" * 64,
        model="test-model",
    )


@pytest.mark.unit
def test_steps_are_timed_and_arguments_redacted() -> None:
    builder = _builder()
    with builder.step("tool", "escalate_to_human", '{"summary": "call 0551234567"}') as span:
        span.tokens_in = 3
        span.tokens_out = 4
    turn = builder.build(
        outcome="resolved", tokens_in=3, tokens_out=4, cost_usd=0.5, guard_events=()
    )
    step = turn.steps[0]
    assert step.kind == "tool"
    assert step.name == "escalate_to_human"
    assert step.status == "ok"
    assert step.tokens_in == 3
    assert step.tokens_out == 4
    assert "[phone]" in step.args_json
    assert "0551234567" not in step.args_json
    assert step.duration_ms >= 0


@pytest.mark.unit
def test_a_raising_step_is_marked_then_re_raised() -> None:
    builder = _builder()
    with pytest.raises(RuntimeError), builder.step("llm", "test-model"):
        raise RuntimeError("provider down")
    turn = builder.build(
        outcome="error",
        tokens_in=0,
        tokens_out=0,
        cost_usd=0.0,
        guard_events=("internal_error",),
        error="internal_error",
    )
    assert turn.steps[0].status == "error"
    assert turn.error == "internal_error"


@pytest.mark.unit
def test_flags_and_guard_events_are_merged_without_duplicates() -> None:
    builder = _builder()
    builder.flag(("injection:jailbreak", "empty"))
    turn = builder.build(
        outcome="refused",
        tokens_in=0,
        tokens_out=0,
        cost_usd=0.0,
        guard_events=("injection:jailbreak", "empty"),
    )
    assert turn.guardrail_events == ("injection:jailbreak", "empty")


@pytest.mark.unit
def test_build_copies_identity_and_counters() -> None:
    builder = _builder()
    turn = builder.build(
        outcome="resolved", tokens_in=11, tokens_out=7, cost_usd=0.000123, guard_events=()
    )
    assert turn.trace_id == builder.trace_id
    assert turn.session_hash == HASH
    assert turn.prompt_version == "1.0.0"
    assert turn.shop_pack_hash == "c" * 64
    assert turn.model == "test-model"
    assert turn.tokens_in == 11
    assert turn.tokens_out == 7
    assert turn.cost_usd == 0.000123
    assert turn.latency_ms >= 0
