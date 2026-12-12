"""Round trip of traced turns through SQLite."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import SqlTurnRepository
from darijadesk.domain.models import Turn, TurnStep

HASH = "a" * 64


def _turn() -> Turn:
    return Turn(
        trace_id="t" * 32,
        ts=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
        session_hash=HASH,
        prompt_version="1.0.0",
        prompt_sha256="b" * 64,
        shop_pack_hash="c" * 64,
        model="test-model",
        outcome="resolved",
        tokens_in=10,
        tokens_out=5,
        cost_usd=0.00002,
        latency_ms=12,
        steps=(
            TurnStep(
                kind="tool",
                name="search_products",
                status="ok",
                duration_ms=3,
                args_json='{"query": "lampe"}',
            ),
        ),
        guardrail_events=("injection:jailbreak",),
    )


@pytest.mark.integration
def test_turn_repository_round_trip(database: Database) -> None:
    repository = SqlTurnRepository(database)
    repository.save(_turn())
    stored = repository.recent()
    assert len(stored) == 1
    assert stored[0].model_dump() == _turn().model_dump()


@pytest.mark.integration
def test_recent_returns_newest_first_and_respects_the_limit(database: Database) -> None:
    repository = SqlTurnRepository(database)
    newer = _turn().model_copy(
        update={"trace_id": "n" * 32, "ts": datetime(2026, 12, 2, tzinfo=UTC)}
    )
    repository.save(_turn())
    repository.save(newer)
    assert repository.recent(limit=1)[0].trace_id == "n" * 32
    assert len(repository.recent()) == 2
