"""Read-only aggregates for the dashboard: traces, handoffs and cost."""

from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import datetime
from math import ceil
from pathlib import Path

from darijadesk.domain.errors import StorageError
from darijadesk.domain.models import FrozenModel, Handoff, HandoffReason, Turn, TurnStep


class DashboardKpis(FrozenModel):
    """Headline numbers over the selected window."""

    turns: int = 0
    conversations: int = 0
    resolution_rate: float = 0.0
    escalation_rate: float = 0.0
    refusal_rate: float = 0.0
    error_rate: float = 0.0
    cost_per_conversation: float = 0.0
    total_cost_usd: float = 0.0
    p95_latency_ms: int = 0


class CostPoint(FrozenModel):
    """One calendar day of spend."""

    day: str
    turns: int
    cost_usd: float


class DashboardSnapshot(FrozenModel):
    """Everything the dashboard renders for one window."""

    kpis: DashboardKpis
    turns: tuple[Turn, ...] = ()
    handoffs: tuple[Handoff, ...] = ()
    guardrail_turns: tuple[Turn, ...] = ()
    cost_by_day: tuple[CostPoint, ...] = ()


def load_snapshot(path: Path, *, since: datetime | None) -> DashboardSnapshot:
    """Read traces and open handoffs without writing to the database."""
    if not path.exists():
        raise StorageError(f"database not found: {path}")
    try:
        connection = _connect(path)
        try:
            turns = tuple(_turns(connection, since))
            handoffs = tuple(_open_handoffs(connection, since))
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise StorageError(f"cannot read the dashboard database: {exc}") from exc
    return DashboardSnapshot(
        kpis=_kpis(turns),
        turns=turns,
        handoffs=handoffs,
        guardrail_turns=tuple(turn for turn in turns if turn.guardrail_events),
        cost_by_day=_cost_by_day(turns),
    )


def _connect(path: Path) -> sqlite3.Connection:
    uri = f"{path.expanduser().resolve().as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    connection.row_factory = sqlite3.Row
    return connection


def _turns(connection: sqlite3.Connection, since: datetime | None) -> Sequence[Turn]:
    sql = "SELECT * FROM turns"
    parameters: tuple[str, ...] = ()
    if since is not None:
        sql += " WHERE ts >= ?"
        parameters = (since.isoformat(),)
    rows = connection.execute(sql + " ORDER BY ts DESC", parameters).fetchall()
    return [_turn(row) for row in rows]


def _turn(row: sqlite3.Row) -> Turn:
    return Turn(
        trace_id=row["trace_id"],
        ts=datetime.fromisoformat(row["ts"]),
        session_hash=row["session_hash"],
        prompt_version=row["prompt_version"],
        prompt_sha256=row["prompt_sha256"],
        shop_pack_hash=row["shop_pack_hash"],
        model=row["model"],
        outcome=row["outcome"],
        tokens_in=row["tokens_in"],
        tokens_out=row["tokens_out"],
        cost_usd=row["cost_usd"],
        latency_ms=row["latency_ms"],
        steps=tuple(TurnStep.model_validate(step) for step in json.loads(row["steps_json"])),
        guardrail_events=tuple(json.loads(row["guardrail_events_json"])),
        error=row["error"],
    )


def _open_handoffs(connection: sqlite3.Connection, since: datetime | None) -> Sequence[Handoff]:
    sql = "SELECT * FROM handoffs WHERE status = 'open'"
    parameters: tuple[str, ...] = ()
    if since is not None:
        sql += " AND created_at >= ?"
        parameters = (since.isoformat(),)
    rows = connection.execute(sql + " ORDER BY created_at DESC, id DESC", parameters).fetchall()
    return [
        Handoff(
            id=row["id"],
            session_hash=row["session_hash"],
            reason=HandoffReason(row["reason"]),
            summary=row["summary"],
            status=row["status"],
            created_at=datetime.fromisoformat(row["created_at"]),
        )
        for row in rows
    ]


def _kpis(turns: Sequence[Turn]) -> DashboardKpis:
    total = len(turns)
    if total == 0:
        return DashboardKpis()
    outcomes = Counter(turn.outcome for turn in turns)
    conversations = {turn.session_hash for turn in turns}
    total_cost = sum(turn.cost_usd for turn in turns)
    return DashboardKpis(
        turns=total,
        conversations=len(conversations),
        resolution_rate=_rate(outcomes["resolved"], total),
        escalation_rate=_rate(outcomes["escalated"], total),
        refusal_rate=_rate(outcomes["refused"], total),
        error_rate=_rate(outcomes["error"], total),
        cost_per_conversation=round(total_cost / len(conversations), 6),
        total_cost_usd=round(total_cost, 6),
        p95_latency_ms=_p95([turn.latency_ms for turn in turns]),
    )


def _rate(numerator: int, denominator: int) -> float:
    return round(numerator / denominator, 4)


def _p95(latencies: Sequence[int]) -> int:
    ordered = sorted(latencies)
    return ordered[max(0, ceil(len(ordered) * 0.95) - 1)]


def _cost_by_day(turns: Sequence[Turn]) -> tuple[CostPoint, ...]:
    daily: dict[str, list[float]] = defaultdict(list)
    for turn in turns:
        daily[turn.ts.date().isoformat()].append(turn.cost_usd)
    return tuple(
        CostPoint(day=day, turns=len(costs), cost_usd=round(sum(costs), 6))
        for day, costs in sorted(daily.items())
    )
