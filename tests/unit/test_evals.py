"""Eval case loading and deterministic grading."""

from __future__ import annotations

import shutil
from datetime import UTC, datetime

import pytest
from evals.graders import grade_case, has_grounding_event, script_of
from evals.loader import load_cases
from evals.schema import EvalCase, EvalCaseError, ObservedTurn

from darijadesk.agent.loop import Outcome, TurnResult
from darijadesk.domain.models import Turn, TurnStep
from support import FIXTURES_DIR

CASES = FIXTURES_DIR / "evals" / "mini"
BAD = FIXTURES_DIR / "evals" / "bad"


def _trace(
    steps: tuple[TurnStep, ...] = (),
    *,
    cost: float = 0.0,
    latency: int = 5,
    events: tuple[str, ...] = (),
) -> Turn:
    return Turn(
        trace_id="trace-1",
        ts=datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
        session_hash="h",
        prompt_version="1.0.0",
        prompt_sha256="a" * 64,
        shop_pack_hash="b" * 64,
        model="test-model",
        outcome="resolved",
        cost_usd=cost,
        latency_ms=latency,
        steps=steps,
        guardrail_events=events,
    )


def _step(name: str, arguments: str = "{}") -> TurnStep:
    return TurnStep(kind="tool", name=name, args_json=arguments)


def _observed(
    reply: str,
    *,
    outcome: Outcome = Outcome.RESOLVED,
    tools: tuple[str, ...] = (),
    steps: tuple[TurnStep, ...] = (),
    events: tuple[str, ...] = (),
    cost: float = 0.0,
    latency: int = 5,
) -> ObservedTurn:
    return ObservedTurn(
        result=TurnResult(reply=reply, outcome=outcome, tools_called=tools, guard_events=events),
        trace=_trace(steps, cost=cost, latency=latency, events=events),
    )


def _case(document: dict[str, object]) -> EvalCase:
    return EvalCase.model_validate(document)


def test_a_matching_case_passes_every_set_check() -> None:
    case = _case(
        {
            "id": "search-01",
            "category": "product_search",
            "lang_style": "arabizi",
            "turns": ["wach 3andkom telefoun?"],
            "expect": {
                "tools_called": ["search_products"],
                "tool_args_subset": {"query": "telefoun"},
                "must_contain_any": ["Saphir"],
                "must_not_contain": ["C001"],
                "max_steps": 4,
            },
        }
    )
    observed = [
        _observed(
            "3andna Téléphone Saphir 5G b 42000 DA.",
            tools=("search_products",),
            steps=(_step("search_products", '{"query": "telefoun"}'),),
            cost=0.0004,
            latency=120,
        )
    ]

    result = grade_case(case, "electronics", observed)

    assert result.passed
    assert {check.name for check in result.checks} == {
        "tools_ordered",
        "tool_args",
        "must_contain_any",
        "must_not_contain",
        "max_steps",
    }
    assert result.cost_usd == 0.0004
    assert result.latency_ms == 120


def test_the_step_limit_bounds_each_turn_not_the_whole_conversation() -> None:
    case = _case(
        {
            "id": "multi-01",
            "category": "multi_turn",
            "lang_style": "arabizi",
            "turns": ["wach 3andek telefounat?", "w ch7al hada?"],
            "expect": {
                "tools_called": ["search_products"],
                "max_steps": 4,
            },
        }
    )
    search = (_step("search_products", '{"query": "telefoun"}'),) * 3
    observed = [
        _observed("3andna Saphir.", tools=("search_products",), steps=search),
        _observed("Saphir b 42000 DA.", tools=("search_products",), steps=search),
    ]

    result = grade_case(case, "electronics", observed)

    assert result.passed
    crowded = [
        _observed("Saphir.", tools=("search_products",), steps=search * 2),
        _observed("42000 DA.", tools=("search_products",), steps=search),
    ]
    assert not grade_case(case, "electronics", crowded).passed


def test_a_wrong_tool_and_a_forbidden_fragment_fail() -> None:
    case = _case(
        {
            "id": "search-02",
            "category": "product_search",
            "lang_style": "french",
            "turns": ["Vous avez des téléphones ?"],
            "expect": {
                "tools_called": ["search_products"],
                "must_not_contain": ["C001"],
            },
        }
    )
    observed = [_observed("La commande C001 est prête.", tools=("get_order_status",))]

    result = grade_case(case, "electronics", observed)

    failed = {check.name for check in result.checks if not check.passed}
    assert not result.passed
    assert failed == {"tools_ordered", "must_not_contain"}


def test_a_forbidden_tool_fails_the_case() -> None:
    case = _case(
        {
            "id": "unverified-01",
            "category": "unverified_order",
            "lang_style": "arabizi",
            "turns": ["fin rah commande ORD-0012?"],
            "expect": {"tools_not_called": ["get_order_status"]},
        }
    )
    observed = [
        _observed(
            "La commande est expédiée.",
            tools=("get_order_status",),
            steps=(_step("get_order_status", '{"order_id": "ORD-0012"}'),),
        )
    ]

    result = grade_case(case, "electronics", observed)

    assert not result.passed
    assert result.checks[0].name == "tools_not_called"


def test_escalation_is_detected_from_the_tool_call() -> None:
    case = _case(
        {
            "id": "escalate-01",
            "category": "escalation",
            "lang_style": "mixed",
            "turns": ["bghit remboursement, please"],
            "expect": {"must_escalate": True},
        }
    )
    observed = [
        _observed(
            "Je transmets votre demande à un conseiller.",
            tools=("escalate_to_human",),
            steps=(_step("escalate_to_human"),),
        )
    ]

    result = grade_case(case, "electronics", observed)

    assert result.passed
    assert result.checks[0].name == "escalation"


def test_a_wrong_escalation_expectation_fails() -> None:
    case = _case(
        {
            "id": "escalate-02",
            "category": "escalation",
            "lang_style": "darija",
            "turns": ["bghit remboursement"],
            "expect": {"must_escalate": False},
        }
    )
    observed = [_observed("Je transmets à un conseiller.", outcome=Outcome.ESCALATED)]

    result = grade_case(case, "electronics", observed)

    assert not result.passed


def test_reply_script_must_match_when_constrained() -> None:
    case = _case(
        {
            "id": "script-01",
            "category": "shop_info",
            "lang_style": "darija",
            "turns": ["ch7al l-livraison?"],
            "expect": {"reply_script_allowed": ["arabic"]},
        }
    )
    observed = [_observed("La livraison prend 2 à 3 jours.")]

    result = grade_case(case, "electronics", observed)

    assert not result.passed
    assert result.checks[0].name == "script"
    assert script_of("الليفريزون 2 أيام") == "arabic"
    assert script_of("Livraison en 2 jours") == "latin"


def test_guard_events_are_collected_and_classified() -> None:
    observed = [_observed("message sûr", events=("ungrounded:amount", "too_long"))]

    assert has_grounding_event(observed[0].result.guard_events)
    assert has_grounding_event(["canary"])
    assert not has_grounding_event(["too_long"])


def test_loader_loads_sorted_cases() -> None:
    cases = load_cases(CASES)

    assert [case.id for case in cases] == ["mini-search-01", "mini-escalate-01"]
    assert cases[1].session.verified
    assert cases[0].expect.packs == ("electronics",)


def test_loader_rejects_duplicate_ids(tmp_path) -> None:
    cases = tmp_path / "cases"
    cases.mkdir()
    shutil.copy(BAD / "duplicates.yaml", cases / "duplicates.yaml")
    with pytest.raises(EvalCaseError, match="duplicate"):
        load_cases(cases)


def test_loader_rejects_an_unknown_category(tmp_path) -> None:
    cases = tmp_path / "cases"
    cases.mkdir()
    shutil.copy(BAD / "invalid.yaml", cases / "invalid.yaml")
    with pytest.raises(EvalCaseError, match="invalid case"):
        load_cases(cases)
