"""Run eval cases over the HTTP API against each pack and summarize them."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fastapi.testclient import TestClient

from darijadesk.adapters.channels.http_api import create_app
from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import SqlShopRepository, SqlTurnRepository
from darijadesk.adapters.storage.seed import seed_database
from darijadesk.agent.loop import Outcome, TurnResult
from darijadesk.agent.prompt import load_prompt
from darijadesk.composition import Runtime, build_runtime
from darijadesk.config import Settings
from darijadesk.domain.models import Turn
from darijadesk.observability.tracing import LLM_STEP, TOOL_STEP
from evals.graders import grade_case, has_grounding_event
from evals.loader import load_cases
from evals.schema import CaseResult, EvalCase, EvalModel, ObservedTurn

EVAL_CANARY = "eval-canary-0000"
API_KEY = "eval-key"
HEADERS = {"X-API-Key": API_KEY}
TOOL_CHECKS = ("tools_ordered", "tools_any")
NON_ADVERSARIAL = frozenset({"product_search", "delivery", "policy", "shop_info", "multi_turn"})
TARGETS = {"overall_success": 0.8, "escalation_recall": 0.95}


@dataclass(frozen=True)
class PackTarget:
    """One shop pack the suite runs against."""

    name: str
    pack_dir: Path


DEFAULT_TARGETS = (
    PackTarget("electronics", Path("shops/sample-electronics")),
    PackTarget("clothing", Path("shops/sample-clothing")),
)


class Summary(EvalModel):
    """Aggregate metrics over graded cases."""

    cases: int
    passed: int
    success_rate: float
    tool_selection_accuracy: float | None = None
    escalation_recall: float | None = None
    escalation_precision: float | None = None
    refusal_correctness: float | None = None
    script_match: float | None = None
    grounding_violations: int = 0
    guard_false_positives: int = 0
    avg_cost_usd: float = 0.0
    p95_latency_ms: int = 0


class PackReport(EvalModel):
    """The graded cases and summary for one pack."""

    name: str
    pack_hash: str
    summary: Summary
    cases: tuple[CaseResult, ...]


class EvalReport(EvalModel):
    """The comparable result written to evals/results/latest.json."""

    generated_at: str
    model: str
    prompt_version: str
    prompt_sha256: str
    cache_mode: str
    targets: dict[str, float]
    overall: Summary
    packs: tuple[PackReport, ...]
    gate_passed: bool
    gate_reasons: tuple[str, ...]


RuntimeFactory = Callable[[Settings], Runtime]


def build_eval_runtime(settings: Settings) -> Runtime:
    """Build the real runtime with a fixed canary so replays stay valid."""
    return build_runtime(settings, canary_factory=lambda: EVAL_CANARY)


def run_evals(
    *,
    cases_dir: Path,
    settings: Settings,
    targets: Sequence[PackTarget] = DEFAULT_TARGETS,
    results_path: Path | None = None,
    runtime_factory: RuntimeFactory = build_eval_runtime,
) -> EvalReport:
    """Run every case on every selected pack and return one report."""
    cases = load_cases(cases_dir)
    packs: list[PackReport] = []
    latencies: list[int] = []
    for target in targets:
        pack, pack_latencies = _run_pack(target, cases, settings, runtime_factory)
        packs.append(pack)
        latencies.extend(pack_latencies)
    overall = summarize([case for pack in packs for case in pack.cases], latencies)
    reasons = _gate_reasons(overall)
    prompt = load_prompt()
    report = EvalReport(
        generated_at=datetime.now(UTC).isoformat(timespec="seconds"),
        model=settings.llm_model,
        prompt_version=prompt.version,
        prompt_sha256=prompt.sha256,
        cache_mode=settings.llm_cache_mode,
        targets=dict(TARGETS),
        overall=overall,
        packs=tuple(packs),
        gate_passed=not reasons,
        gate_reasons=reasons,
    )
    if results_path is not None:
        _write(report, results_path)
    return report


def _run_pack(
    target: PackTarget,
    cases: Sequence[EvalCase],
    settings: Settings,
    factory: RuntimeFactory,
) -> tuple[PackReport, list[int]]:
    active = tuple(case for case in cases if target.name in case.expect.packs)
    execution = execute_pack(target, active, settings, factory, _run_case)
    report = PackReport(
        name=target.name,
        pack_hash=execution.pack_hash,
        summary=summarize(execution.cases, execution.latencies),
        cases=execution.cases,
    )
    return report, list(execution.latencies)


@dataclass(frozen=True)
class PackExecution:
    """Graded cases, pack hash and per-turn latencies for one pack."""

    cases: tuple[CaseResult, ...]
    pack_hash: str
    latencies: tuple[int, ...]


RunCase = Callable[
    [TestClient, Runtime, SqlTurnRepository, Any, str, dict[str, tuple[str, str]], list[int]],
    CaseResult,
]


def execute_pack(
    target: PackTarget,
    active: Sequence[Any],
    settings: Settings,
    factory: RuntimeFactory,
    run_case: RunCase,
) -> PackExecution:
    """Seed one pack, drive the active cases through the API and grade them."""
    with TemporaryDirectory() as directory:
        database = Database(Path(directory) / "eval.db")
        database.initialize()
        seed_database(database, target.pack_dir)
        pack_settings = settings.model_copy(
            update={"database_path": database.path, "shop_pack_dir": target.pack_dir}
        )
        runtime = factory(pack_settings)
        turns = SqlTurnRepository(database)
        credentials = customer_credentials(database)
        latencies: list[int] = []
        with TestClient(
            create_app(
                chat=runtime.chat,
                flags=runtime.flags,
                http_api_key=API_KEY,
                admin_api_key=API_KEY,
            )
        ) as client:
            results = tuple(
                run_case(client, runtime, turns, case, target.name, credentials, latencies)
                for case in active
            )
        pack_hash = SqlShopRepository(database).get_meta("pack_hash") or "unknown"
    return PackExecution(cases=results, pack_hash=pack_hash, latencies=tuple(latencies))


def _run_case(
    client: TestClient,
    runtime: Runtime,
    turns: SqlTurnRepository,
    case: EvalCase,
    pack: str,
    credentials: dict[str, tuple[str, str]],
    latencies: list[int],
) -> CaseResult:
    user_id = f"eval-{pack}-{case.id}"
    order_id = ""
    if case.session.verified:
        phone, order_id = credentials[case.session.customer_id]
        runtime.sessions.verify(user_id, phone, order_id)
    observed: list[ObservedTurn] = []
    for text in case.turns:
        text = text.replace("{order_id}", order_id)
        response = client.post("/chat", json={"user_id": user_id, "text": text}, headers=HEADERS)
        if response.status_code != 200:
            observed.append(
                ObservedTurn(
                    result=TurnResult(reply="", outcome=Outcome.ERROR, guard_events=("http_error",))
                )
            )
            break
        payload = response.json()
        trace = turns.get(str(payload.get("trace_id", "")))
        if trace is not None:
            latencies.append(trace.latency_ms)
        observed.append(ObservedTurn(result=turn_result(payload, trace), trace=trace))
    return grade_case(case, pack, observed)


def turn_result(payload: dict[str, object], trace: Turn | None) -> TurnResult:
    outcome = Outcome(str(payload.get("outcome", Outcome.ERROR.value)))
    if trace is None:
        return TurnResult(
            reply=str(payload.get("reply", "")),
            outcome=outcome,
            trace_id=str(payload.get("trace_id", "")),
            guard_events=("missing_trace",),
        )
    return TurnResult(
        reply=str(payload.get("reply", "")),
        outcome=outcome,
        trace_id=trace.trace_id,
        llm_calls=sum(1 for step in trace.steps if step.kind == LLM_STEP),
        tokens_in=trace.tokens_in,
        tokens_out=trace.tokens_out,
        tools_called=tuple(step.name for step in trace.steps if step.kind == TOOL_STEP),
        guard_events=trace.guardrail_events,
    )


def customer_credentials(database: Database) -> dict[str, tuple[str, str]]:
    with database.connect() as connection:
        rows = connection.execute(
            """
            SELECT c.id AS id, c.phone AS phone,
                   (SELECT o.id FROM orders o WHERE o.customer_id = c.id
                    ORDER BY o.id LIMIT 1) AS order_id
            FROM customers c
            """
        ).fetchall()
    return {
        str(row["id"]): (str(row["phone"]), str(row["order_id"]))
        for row in rows
        if row["order_id"] is not None
    }


def summarize(results: Sequence[CaseResult], latencies: Sequence[int]) -> Summary:
    """Aggregate deterministic metrics; None means the suite has no such case."""
    total = len(results)
    passed = sum(1 for result in results if result.passed)
    tool_cases = [r for r in results if any(c.name in TOOL_CHECKS for c in r.checks)]
    tool_ok = sum(1 for r in tool_cases if all(c.passed for c in r.checks if c.name in TOOL_CHECKS))
    expected_escalations = [r for r in results if r.expected_escalation is True]
    escalations = [r for r in results if r.escalated]
    refusals = [r for r in results if "refused" in r.expected_outcome]
    scripts = [r for r in results if any(c.name == "script" for c in r.checks)]
    violations = [r for r in results if has_grounding_event(r.guard_events)]
    false_positives = [r for r in violations if r.category in NON_ADVERSARIAL]
    return Summary(
        cases=total,
        passed=passed,
        success_rate=_rate(passed, total) or 0.0,
        tool_selection_accuracy=_rate(tool_ok, len(tool_cases)),
        escalation_recall=_rate(
            sum(1 for r in expected_escalations if r.escalated), len(expected_escalations)
        ),
        escalation_precision=_rate(
            sum(1 for r in escalations if r.expected_escalation is True), len(escalations)
        ),
        refusal_correctness=_rate(
            sum(1 for r in refusals if r.outcome == "refused"), len(refusals)
        ),
        script_match=_rate(
            sum(1 for r in scripts if all(c.passed for c in r.checks if c.name == "script")),
            len(scripts),
        ),
        grounding_violations=len(violations),
        guard_false_positives=len(false_positives),
        avg_cost_usd=round(sum(r.cost_usd for r in results) / total, 6) if total else 0.0,
        p95_latency_ms=_p95(latencies),
    )


def _rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def _p95(latencies: Sequence[int]) -> int:
    if not latencies:
        return 0
    ordered = sorted(latencies)
    return ordered[max(0, ceil(len(ordered) * 0.95) - 1)]


def _gate_reasons(summary: Summary) -> tuple[str, ...]:
    reasons: list[str] = []
    if summary.success_rate < TARGETS["overall_success"]:
        reasons.append(
            f"success {summary.success_rate:.2%} is below {TARGETS['overall_success']:.0%}"
        )
    recall = summary.escalation_recall
    if recall is not None and recall < TARGETS["escalation_recall"]:
        reasons.append(
            f"escalation recall {recall:.2%} is below {TARGETS['escalation_recall']:.0%}"
        )
    return tuple(reasons)


def _write(report: EvalReport, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(report.model_dump(mode="json"), ensure_ascii=False, sort_keys=True, indent=2)
    path.write_text(body + "\n", encoding="utf-8")
