"""Operator CLI: kill switch and retention purge."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlFlagRepository,
    SqlHandoffRepository,
    SqlMessageRepository,
    SqlSessionRepository,
    SqlTurnRepository,
)
from darijadesk.cli import app
from darijadesk.domain.models import HandoffReason, MessageRole, Session, Turn

runner = CliRunner()
HASH_OLD = "a" * 64
HASH_NEW = "b" * 64


def _turn(trace_id: str, ts: datetime) -> Turn:
    return Turn(
        trace_id=trace_id,
        ts=ts,
        session_hash=HASH_OLD,
        prompt_version="1.0.0",
        prompt_sha256="c" * 64,
        shop_pack_hash="d" * 64,
        model="test-model",
        outcome="resolved",
    )


@pytest.mark.integration
def test_kill_and_resume_toggle_the_flag(tmp_path: Path) -> None:
    path = tmp_path / "flags.db"
    result = runner.invoke(app, ["kill", "--database", str(path)])
    assert result.exit_code == 0
    assert "on" in result.output
    assert SqlFlagRepository(Database(path)).get_bool("kill_switch") is True

    result = runner.invoke(app, ["resume", "--database", str(path)])
    assert result.exit_code == 0
    assert "off" in result.output
    assert SqlFlagRepository(Database(path)).get_bool("kill_switch") is False


@pytest.mark.integration
def test_purge_removes_only_rows_older_than_the_cutoff(tmp_path: Path) -> None:
    path = tmp_path / "purge.db"
    database = Database(path)
    database.initialize()
    old = datetime.now(UTC) - timedelta(days=90)
    fresh = datetime.now(UTC) - timedelta(days=1)

    messages = SqlMessageRepository(database)
    messages.append(HASH_OLD, MessageRole.USER, "ancien", old)
    messages.append(HASH_NEW, MessageRole.USER, "recent", fresh)
    turns = SqlTurnRepository(database)
    turns.save(_turn("o" * 32, old))
    turns.save(_turn("n" * 32, fresh))
    handoffs = SqlHandoffRepository(database)
    handoffs.create(HASH_OLD, HandoffReason.UNRESOLVED, "ancien", old)
    handoffs.create(HASH_NEW, HandoffReason.UNRESOLVED, "recent", fresh)
    sessions = SqlSessionRepository(database)
    sessions.save(Session(session_hash=HASH_OLD, last_seen=old))
    sessions.save(Session(session_hash=HASH_NEW, last_seen=fresh))
    with database.transaction() as connection:
        connection.execute(
            "INSERT INTO processed_updates (update_id, created_at) VALUES (?, ?)",
            (1, old.isoformat()),
        )
        connection.execute(
            "INSERT INTO processed_updates (update_id, created_at) VALUES (?, ?)",
            (2, fresh.isoformat()),
        )

    result = runner.invoke(app, ["purge", "--days", "30", "--database", str(path)])

    assert result.exit_code == 0
    assert "purged 5 rows older than 30 days" in result.output
    assert [message.content for message in messages.recent(HASH_OLD, 10)] == []
    assert [message.content for message in messages.recent(HASH_NEW, 10)] == ["recent"]
    assert [turn.trace_id for turn in turns.recent()] == ["n" * 32]
    assert [handoff.summary for handoff in handoffs.open_handoffs()] == ["recent"]
    assert sessions.get(HASH_OLD) is None
    assert sessions.get(HASH_NEW) is not None
    with database.connect() as connection:
        remaining = [
            row["update_id"] for row in connection.execute("SELECT * FROM processed_updates")
        ]
    assert remaining == [2]


@pytest.mark.integration
def test_purge_requires_a_positive_day_count(tmp_path: Path) -> None:
    result = runner.invoke(app, ["purge", "--days", "0", "--database", str(tmp_path / "purge.db")])
    assert result.exit_code == 2
