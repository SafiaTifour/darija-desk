"""The Streamlit dashboard renders a seeded trace database without errors."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import SqlHandoffRepository, SqlTurnRepository
from darijadesk.domain.models import HandoffReason, Turn, TurnStep

APP = Path(__file__).resolve().parents[2] / "dashboard" / "app.py"


def _seed_traces(database: Database) -> None:
    now = datetime.now(UTC)
    turns = SqlTurnRepository(database)
    for index, outcome in enumerate(("resolved", "escalated", "refused", "error")):
        turns.save(
            Turn(
                trace_id=f"{index}" * 32,
                ts=now,
                session_hash=f"{index}" * 64,
                prompt_version="1.0.2",
                prompt_sha256="b" * 64,
                shop_pack_hash="c" * 64,
                model="test-model",
                outcome=outcome,
                tokens_in=100,
                tokens_out=20,
                cost_usd=0.001,
                latency_ms=100 + index,
                steps=(
                    TurnStep(kind="llm", name="complete", status="ok", duration_ms=90),
                    TurnStep(kind="tool", name="search_products", status="ok", duration_ms=5),
                ),
                guardrail_events=("injection:jailbreak",) if outcome == "refused" else (),
            )
        )
    SqlHandoffRepository(database).create(
        "0" * 64, HandoffReason.HUMAN_REQUEST, "asked for a human", now
    )


@pytest.fixture
def dashboard_app(monkeypatch: pytest.MonkeyPatch, database: Database) -> AppTest:
    _seed_traces(database)
    monkeypatch.setenv("DATABASE_PATH", str(database.path))
    return AppTest.from_file(str(APP), default_timeout=30)


@pytest.mark.integration
def test_the_dashboard_runs_and_shows_every_section(dashboard_app: AppTest) -> None:
    at = dashboard_app.run()

    assert not at.exception
    assert {metric.label for metric in at.metric} >= {
        "Resolution rate",
        "Escalation rate",
        "Refusal rate",
        "Error rate",
        "Cost per conversation",
        "p95 latency",
    }
    assert {heading.value for heading in at.subheader} >= {
        "Turn explorer",
        "Handoff queue",
        "Guardrail events",
        "Cost over time",
    }


@pytest.mark.integration
def test_the_step_view_follows_the_selected_turn(dashboard_app: AppTest) -> None:
    at = dashboard_app.run()

    inspector = next(box for box in at.selectbox if box.label == "Inspect a turn")
    assert len(inspector.options) == 4
    inspector.set_value("1" * 32).run()

    assert not at.exception
    steps = at.dataframe[1].value
    assert list(steps["name"]) == ["complete", "search_products"]
    assert steps["duration_ms"].tolist() == [90, 5]


@pytest.mark.integration
def test_switching_the_window_keeps_the_page_healthy(dashboard_app: AppTest) -> None:
    at = dashboard_app.run()

    window = at.sidebar.selectbox[0]
    assert list(window.options) == ["Last 24 hours", "Last 7 days", "Last 30 days", "All time"]
    window.set_value("All time").run()

    assert not at.exception
    assert any(metric.label == "Resolution rate" for metric in at.metric)
