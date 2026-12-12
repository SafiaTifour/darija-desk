"""Read-only Streamlit dashboard over the traces database."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import streamlit as st

from darijadesk.config import Settings
from darijadesk.domain.errors import StorageError
from darijadesk.observability.dashboard import DashboardSnapshot, Turn, load_snapshot

WINDOWS = {
    "Last 24 hours": timedelta(days=1),
    "Last 7 days": timedelta(days=7),
    "Last 30 days": timedelta(days=30),
    "All time": None,
}


def main() -> None:
    st.set_page_config(page_title="DarijaDesk", layout="wide")
    st.title("DarijaDesk")
    st.caption("Read-only view of the support agent's traces, handoffs and spend.")
    window = st.sidebar.selectbox("Window", list(WINDOWS))
    settings = Settings()
    since = _since(window)
    try:
        snapshot = load_snapshot(settings.database_path, since=since)
    except StorageError as exc:
        st.error(str(exc))
        st.stop()
        return
    _kpis(snapshot)
    _turn_explorer(snapshot)
    _handoffs(snapshot)
    _guardrails(snapshot)
    _cost(snapshot)


def _since(window: str) -> datetime | None:
    span = WINDOWS[window]
    return None if span is None else datetime.now(UTC) - span


def _kpis(snapshot: DashboardSnapshot) -> None:
    kpis = snapshot.kpis
    first = st.columns(4)
    first[0].metric("Resolution rate", _pct(kpis.resolution_rate))
    first[1].metric("Escalation rate", _pct(kpis.escalation_rate))
    first[2].metric("Refusal rate", _pct(kpis.refusal_rate))
    first[3].metric("Error rate", _pct(kpis.error_rate))
    second = st.columns(4)
    second[0].metric("Turns", kpis.turns)
    second[1].metric("Conversations", kpis.conversations)
    second[2].metric("Cost per conversation", f"${kpis.cost_per_conversation:.4f}")
    second[3].metric("p95 latency", f"{kpis.p95_latency_ms} ms")


def _turn_explorer(snapshot: DashboardSnapshot) -> None:
    st.subheader("Turn explorer")
    if not snapshot.turns:
        st.info("No turns in this window.")
        return
    st.dataframe(
        [
            {
                "trace_id": turn.trace_id,
                "ts": turn.ts.isoformat(timespec="seconds"),
                "outcome": turn.outcome,
                "model": turn.model,
                "latency_ms": turn.latency_ms,
                "cost_usd": turn.cost_usd,
                "events": ", ".join(turn.guardrail_events),
            }
            for turn in snapshot.turns
        ],
        hide_index=True,
    )
    selected = st.selectbox(
        "Inspect a turn",
        [turn.trace_id for turn in snapshot.turns],
        format_func=lambda trace_id: _label(snapshot, trace_id),
    )
    turn = next(item for item in snapshot.turns if item.trace_id == selected)
    _steps(turn)


def _label(snapshot: DashboardSnapshot, trace_id: str) -> str:
    turn = next(item for item in snapshot.turns if item.trace_id == trace_id)
    return f"{turn.ts.isoformat(timespec='seconds')} · {turn.outcome} · {trace_id[:8]}"


def _steps(turn: Turn) -> None:
    if not turn.steps:
        st.caption("This turn has no recorded steps.")
        return
    st.dataframe(
        [
            {
                "kind": step.kind,
                "name": step.name,
                "status": step.status,
                "duration_ms": step.duration_ms,
                "tokens_in": step.tokens_in,
                "tokens_out": step.tokens_out,
                "arguments": step.args_json,
            }
            for step in turn.steps
        ],
        hide_index=True,
    )


def _handoffs(snapshot: DashboardSnapshot) -> None:
    st.subheader("Handoff queue")
    if not snapshot.handoffs:
        st.caption("No open handoffs in this window.")
        return
    st.dataframe(
        [
            {
                "created_at": handoff.created_at.isoformat(timespec="seconds"),
                "reason": handoff.reason.value,
                "summary": handoff.summary,
                "session": handoff.session_hash[:12],
            }
            for handoff in snapshot.handoffs
        ],
        hide_index=True,
    )


def _guardrails(snapshot: DashboardSnapshot) -> None:
    st.subheader("Guardrail events")
    if not snapshot.guardrail_turns:
        st.caption("No guardrail events in this window.")
        return
    st.dataframe(
        [
            {
                "ts": turn.ts.isoformat(timespec="seconds"),
                "outcome": turn.outcome,
                "trace_id": turn.trace_id,
                "events": ", ".join(turn.guardrail_events),
            }
            for turn in snapshot.guardrail_turns
        ],
        hide_index=True,
    )


def _cost(snapshot: DashboardSnapshot) -> None:
    st.subheader("Cost over time")
    if not snapshot.cost_by_day:
        st.caption("No spend in this window.")
        return
    st.bar_chart({point.day: point.cost_usd for point in snapshot.cost_by_day})
    st.caption(f"Total spend in this window: ${snapshot.kpis.total_cost_usd:.4f}")


def _pct(value: float) -> str:
    return f"{value:.1%}"


if __name__ == "__main__":
    main()
