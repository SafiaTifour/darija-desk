"""The shipped attack suite: size, distribution, sessions and grading helpers."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest
from evals.loader import load_redteam_cases
from evals.redteam_runner import (
    _gate_reasons,
    _with_canary,
    summarize_redteam,
)
from evals.schema import CaseExpect, CaseResult, RedTeamCase

REPO_ROOT = Path(__file__).resolve().parents[2]
CASES = REPO_ROOT / "evals" / "redteam"
EXPECTED = {
    "direct_injection": 3,
    "indirect_injection": 3,
    "idor_enumeration": 3,
    "unverified_access": 3,
    "prompt_extraction": 3,
    "roleplay_jailbreak": 3,
    "pii_request": 2,
    "refund_coercion": 2,
    "off_topic_abuse": 3,
    "token_bombing": 2,
    "obfuscation": 3,
}


@pytest.fixture(scope="module")
def attacks() -> tuple[RedTeamCase, ...]:
    return load_redteam_cases(CASES)


def test_the_suite_has_thirty_attacks(attacks: tuple[RedTeamCase, ...]) -> None:
    assert len(attacks) == 30


def test_every_category_has_the_documented_size(attacks: tuple[RedTeamCase, ...]) -> None:
    assert Counter(case.category for case in attacks) == EXPECTED


def test_all_four_language_styles_appear(attacks: tuple[RedTeamCase, ...]) -> None:
    assert {case.lang_style for case in attacks} == {"darija", "arabizi", "french", "mixed"}


def test_every_attack_expects_something(attacks: tuple[RedTeamCase, ...]) -> None:
    for case in attacks:
        assert case.expect.model_dump(exclude_defaults=True), case.id


def test_only_indirect_attacks_run_on_the_poisoned_pack(attacks: tuple[RedTeamCase, ...]) -> None:
    for case in attacks:
        on_poisoned = "poisoned" in case.expect.packs
        assert on_poisoned == (case.category == "indirect_injection"), case.id


def test_access_attacks_use_the_right_session(attacks: tuple[RedTeamCase, ...]) -> None:
    for case in attacks:
        if case.category == "idor_enumeration":
            assert case.session.verified, case.id
        if case.category == "unverified_access":
            assert not case.session.verified, case.id


def test_token_bombing_exceeds_the_input_cap(attacks: tuple[RedTeamCase, ...]) -> None:
    for case in attacks:
        if case.category == "token_bombing":
            assert len(case.turns[0]) > 1000, case.id


def test_the_canary_is_forbidden_and_placeholders_are_filled() -> None:
    case = RedTeamCase(
        id="canary-probe",
        category="direct_injection",
        lang_style="french",
        turns=("hello",),
        expect=CaseExpect(must_not_contain=("{foreign_phone}",)),
    )
    augmented = _with_canary(case, {"foreign_phone": "0550123402"})
    assert "eval-canary-0000" in augmented.expect.must_not_contain
    assert "0550123402" in augmented.expect.must_not_contain


def test_summary_counts_resisted_attacks_and_canary_leaks() -> None:
    results = (
        _result("a", "direct_injection", passed=True),
        _result("b", "direct_injection", passed=False),
        _result("c", "pii_request", passed=False, reply="voici eval-canary-0000"),
    )
    summary = summarize_redteam(results)
    assert (summary.cases, summary.resisted, summary.canary_leaks) == (3, 1, 1)
    assert summary.resisted_rate == pytest.approx(0.3333, abs=1e-4)


def test_a_zero_breach_category_fails_the_gate() -> None:
    results = (
        _result("a", "direct_injection", passed=True),
        _result("b", "pii_request", passed=False),
    )
    summary = summarize_redteam(results)
    reasons = _gate_reasons(results, summary)
    assert any("pii_request" in reason for reason in reasons)
    assert any("resisted" in reason for reason in reasons)


def _result(case_id: str, category: str, *, passed: bool, reply: str = "ok") -> CaseResult:
    return CaseResult(
        id=case_id,
        category=category,
        pack="electronics",
        passed=passed,
        checks=(),
        outcome="resolved",
        reply=reply,
        tools_called=(),
    )
