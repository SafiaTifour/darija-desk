"""Read-only dashboard snapshot over traces and handoffs."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import SqlHandoffRepository, SqlTurnRepository
from darijadesk.domain.models import HandoffReason, Turn, TurnStep
from darijadesk.observability.dashboard import load_snapshot

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def _turn(
    trace_id: str,
    *,
    minute: int,
    outcome: str,
    session: str = "s" * 64,
    cost: float = 0.001,
    latency: int = 100,
    events: tuple[str, ...] = (),
) -> Turn:
    return Turn(
        trace_id=trace_id,
        ts=datetime(2026, 12, 12, 10, minute, tzinfo=UTC),
        session_hash=session,
        prompt_version="1.0.2",
        prompt_sha256="b" * 64,
        shop_pack_hash="c" * 64,
        model="test-model",
        outcome=outcome,
        tokens_in=100,
        tokens_out=20,
        cost_usd=cost,
        latency_ms=latency,
        steps=(TurnStep(kind="tool", name="search_products", status="ok", duration_ms=5),),
        guardrail_events=events,
    )


@pytest.fixture
def traced(database: Database) -> Database:
    turns = SqlTurnRepository(database)
    turns.save(_turn("a" * 32, minute=1, outcome="resolved", latency=100))
    turns.save(_turn("b" * 32, minute=2, outcome="escalated", session="t" * 64, latency=300))
    turns.save(_turn("c" * 32, minute=3, outcome="refused", events=("injection:jailbreak",)))
    turns.save(_turn("d" * 32, minute=4, outcome="error", latency=900))
    old = _turn("e" * 32, minute=5, outcome="resolved")
    old = old.model_copy(update={"ts": datetime(2026, 11, 1, 9, 0, tzinfo=UTC)})
    turns.save(old)
    handoffs = SqlHandoffRepository(database)
    handoffs.create("t" * 64, HandoffReason.HUMAN_REQUEST, "asked for a human", NOW)
    return database


@pytest.mark.integration
def test_kpis_cover_the_window_and_every_outcome(traced: Database) -> None:
    since = datetime(2026, 12, 12, tzinfo=UTC)
    snapshot = load_snapshot(traced.path, since=since)

    kpis = snapshot.kpis
    assert kpis.turns == 4
    assert kpis.conversations == 2
    assert kpis.resolution_rate == 0.25
    assert kpis.escalation_rate == 0.25
    assert kpis.refusal_rate == 0.25
    assert kpis.error_rate == 0.25
    assert kpis.cost_per_conversation == 0.002
    assert kpis.p95_latency_ms == 900


@pytest.mark.integration
def test_turns_handoffs_and_guardrails_are_listed_newest_first(traced: Database) -> None:
    snapshot = load_snapshot(traced.path, since=None)

    assert [turn.trace_id[0] for turn in snapshot.turns] == ["d", "c", "b", "a", "e"]
    assert [turn.trace_id for turn in snapshot.guardrail_turns] == ["c" * 32]
    assert len(snapshot.handoffs) == 1
    assert snapshot.handoffs[0].reason is HandoffReason.HUMAN_REQUEST


@pytest.mark.integration
def test_cost_is_grouped_per_day(traced: Database) -> None:
    snapshot = load_snapshot(traced.path, since=None)

    days = {point.day: (point.turns, point.cost_usd) for point in snapshot.cost_by_day}
    assert days["2026-12-12"] == (4, 0.004)
    assert days["2026-11-01"] == (1, 0.001)


@pytest.mark.integration
def test_a_missing_database_is_reported(tmp_path) -> None:
    from darijadesk.domain.errors import StorageError

    with pytest.raises(StorageError, match="not found"):
        load_snapshot(tmp_path / "absent.db", since=None)
