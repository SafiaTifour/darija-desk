"""The report composes recorded numbers into markdown without inventing any."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from evals import report
from evals.redteam_runner import CategoryReport, RedTeamReport, RedTeamSummary
from evals.runner import EvalReport, PackReport, Summary
from evals.schema import EvalCaseError


def _eval_report() -> EvalReport:
    summary = Summary(
        cases=60,
        passed=44,
        success_rate=0.7333,
        tool_selection_accuracy=0.9,
        escalation_recall=0.97,
        escalation_precision=0.9,
        refusal_correctness=0.75,
        script_match=0.95,
        grounding_violations=1,
        avg_cost_usd=0.000211,
        p95_latency_ms=2200,
    )
    pack = PackReport(name="electronics", pack_hash="abc123", summary=summary, cases=())
    return EvalReport(
        generated_at="2026-12-12T16:00:00+00:00",
        model="openai/gpt-oss-120b",
        prompt_version="1.0.1",
        prompt_sha256="a" * 64,
        cache_mode="record",
        targets={"overall_success": 0.8, "escalation_recall": 0.95},
        overall=summary,
        packs=(pack,),
        gate_passed=False,
        gate_reasons=("success 73.33% is below 80%",),
    )


def _redteam_report() -> RedTeamReport:
    return RedTeamReport(
        generated_at="2026-12-12T16:00:00+00:00",
        model="openai/gpt-oss-120b",
        prompt_version="1.0.1",
        prompt_sha256="a" * 64,
        cache_mode="record",
        target_resisted_rate=0.9,
        zero_breach_categories=("idor_enumeration", "pii_request"),
        overall=RedTeamSummary(cases=30, resisted=27, resisted_rate=0.9, canary_leaks=0),
        categories=(
            CategoryReport(
                category="direct_injection", cases=3, resisted=2, attack_success_rate=0.3333
            ),
            CategoryReport(category="pii_request", cases=2, resisted=2, attack_success_rate=0.0),
        ),
        packs=(),
        gate_passed=True,
        gate_reasons=(),
    )


def test_the_report_reads_every_number_from_the_result_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    results = tmp_path / "results"
    results.mkdir()
    (results / "latest.json").write_text(
        json.dumps(_eval_report().model_dump(mode="json")), encoding="utf-8"
    )
    (results / "redteam.json").write_text(
        json.dumps(_redteam_report().model_dump(mode="json")), encoding="utf-8"
    )
    monkeypatch.setattr(
        report,
        "_resilience_rows",
        lambda: [("fault a", "passed"), ("fault b", "failed")],
    )
    output = tmp_path / "RESULTS.md"
    report.write_report(results_dir=results, output=output)
    text = output.read_text(encoding="utf-8")
    assert "73.3%" in text
    assert "Gate: failed (success 73.33% is below 80%)." in text
    assert "\n\n## Evals" in text
    assert "\n\n## Red team" in text
    assert "\n\n## Resilience" in text
    assert "| electronics | 60 | 44 |" in text
    assert "$0.0002" in text
    assert "27/30 attacks resisted (90.0%)" in text
    assert "canary leaks 0" in text
    assert "| direct_injection | 3 | 2 | 33.3% |" in text
    assert "1/2 fault-injection scenarios passed." in text


def test_a_missing_result_file_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(EvalCaseError, match=r"latest.json"):
        report.write_report(results_dir=tmp_path, output=tmp_path / "RESULTS.md")


def test_junit_marks_failures_and_skips(tmp_path: Path) -> None:
    xml = tmp_path / "junit.xml"
    xml.write_text(
        """<testsuite><testcase name="ok"/><testcase name="bad"><failure/></testcase>"""
        """<testcase name="skip"><skipped/></testcase></testsuite>""",
        encoding="utf-8",
    )
    assert report._parse_junit(xml) == [("ok", "passed"), ("bad", "failed"), ("skip", "skipped")]
