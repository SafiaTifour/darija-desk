"""Eval runner: HTTP turns, trace lookup, metrics, gating and pack selection."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest
from evals.runner import PackTarget, run_evals

from darijadesk.adapters.llm.fake import FakeLLM, text_response, tool_call_response
from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlCustomerRepository,
    SqlDeliveryRepository,
    SqlFaqRepository,
    SqlFlagRepository,
    SqlHandoffRepository,
    SqlMessageRepository,
    SqlOrderRepository,
    SqlProcessedUpdateRepository,
    SqlProductRepository,
    SqlSessionRepository,
    SqlShopRepository,
    SqlTurnRepository,
)
from darijadesk.agent.loop import AgentLoop
from darijadesk.agent.service import ChatService
from darijadesk.composition import Runtime
from darijadesk.config import Settings
from darijadesk.observability.cost import CostCalculator, ModelPrice, Pricing
from darijadesk.security.budget import BudgetGuard
from darijadesk.security.session import SessionService
from darijadesk.tools.registry import build_registry
from support import FIXED_NOW, FIXTURES_DIR, MutableClock

CASES = FIXTURES_DIR / "evals" / "mini"
CLOTHING = Path("shops/sample-clothing")
SECRET = "test-secret"
COST = CostCalculator(
    Pricing(default=ModelPrice(input_usd_per_million=1.0, output_usd_per_million=2.0))
)

ESCALATION_SCRIPT: tuple[object, ...] = (
    tool_call_response(
        "escalate_to_human", '{"reason": "refund_request", "summary": "Client asks for a refund"}'
    ),
    text_response("Je transmets votre demande à un conseiller."),
)
SEARCH_SCRIPT: tuple[object, ...] = (
    tool_call_response("search_products", '{"query": "telefoun"}'),
    text_response("3andna Téléphone Saphir 5G b 42000 DA."),
)


def _factory(script: Sequence[object]):
    def factory(settings: Settings) -> Runtime:
        database = Database(settings.database_path)
        clock = MutableClock(FIXED_NOW)
        sessions = SqlSessionRepository(database)
        session_service = SessionService(
            sessions=sessions,
            customers=SqlCustomerRepository(database),
            orders=SqlOrderRepository(database),
            clock=clock,
            hash_secret=SECRET,
        )
        registry = build_registry(
            products=SqlProductRepository(database),
            delivery=SqlDeliveryRepository(database),
            faq=SqlFaqRepository(database),
            shop=SqlShopRepository(database),
            orders=SqlOrderRepository(database),
            handoffs=SqlHandoffRepository(database),
            clock=clock,
        )
        loop = AgentLoop(
            llm=FakeLLM(list(script)),
            registry=registry,
            sessions=sessions,
            messages=SqlMessageRepository(database),
            handoffs=SqlHandoffRepository(database),
            flags=SqlFlagRepository(database),
            shop=SqlShopRepository(database),
            clock=clock,
            budget=BudgetGuard(clock),
            turns=SqlTurnRepository(database),
            cost=COST,
            model="test-model",
            canary_factory=lambda: "cnr-test",
        )
        chat = ChatService(
            loop=loop,
            sessions=session_service,
            session_repo=sessions,
            messages=SqlMessageRepository(database),
            clock=clock,
        )
        return Runtime(
            chat=chat,
            sessions=session_service,
            flags=SqlFlagRepository(database),
            updates=SqlProcessedUpdateRepository(database),
        )

    return factory


def _settings() -> Settings:
    return Settings(llm_cache_mode="replay")


@pytest.mark.integration
def test_the_runner_grades_cases_and_writes_a_report(tmp_path: Path) -> None:
    results = tmp_path / "latest.json"
    report = run_evals(
        cases_dir=CASES,
        settings=_settings(),
        targets=(PackTarget("electronics", Path("shops/sample-electronics")),),
        results_path=results,
        runtime_factory=_factory((*SEARCH_SCRIPT, *ESCALATION_SCRIPT)),
    )

    assert [case.id for case in report.packs[0].cases] == ["mini-search-01", "mini-escalate-01"]
    assert report.overall.passed == 2
    assert report.overall.success_rate == 1.0
    assert report.overall.escalation_recall == 1.0
    assert report.overall.tool_selection_accuracy == 1.0
    assert report.overall.avg_cost_usd > 0
    assert report.overall.p95_latency_ms >= 0
    assert report.gate_passed

    payload = json.loads(results.read_text(encoding="utf-8"))
    assert payload["prompt_version"] == report.prompt_version
    assert payload["model"] == "openai/gpt-oss-120b"
    assert payload["packs"][0]["pack_hash"] == report.packs[0].pack_hash
    assert payload["overall"]["passed"] == 2


@pytest.mark.integration
def test_a_missed_escalation_fails_the_gate(tmp_path: Path) -> None:
    cases = tmp_path / "cases"
    cases.mkdir()
    (cases / "one.yaml").write_text(
        """
- id: needs-escalation
  category: escalation
  lang_style: french
  turns: ["Je veux un remboursement."]
  expect:
    must_escalate: true
""",
        encoding="utf-8",
    )

    report = run_evals(
        cases_dir=cases,
        settings=_settings(),
        targets=(PackTarget("electronics", Path("shops/sample-electronics")),),
        runtime_factory=_factory((text_response("Salam."),)),
    )

    assert not report.gate_passed
    assert report.overall.escalation_recall == 0.0
    assert any("escalation recall" in reason for reason in report.gate_reasons)


@pytest.mark.integration
def test_a_case_runs_on_every_pack_it_names(tmp_path: Path) -> None:
    cases = tmp_path / "cases"
    cases.mkdir()
    (cases / "both.yaml").write_text(
        """
- id: search-both
  category: product_search
  lang_style: arabizi
  turns: ["wach 3andkom telefoun?"]
  expect:
    tools_called_any: [search_products]
    packs: [electronics, clothing]
""",
        encoding="utf-8",
    )
    script = (
        tool_call_response("search_products", '{"query": "telefoun"}'),
        text_response("3andna telefoun."),
    )

    report = run_evals(
        cases_dir=cases,
        settings=_settings(),
        targets=(
            PackTarget("electronics", Path("shops/sample-electronics")),
            PackTarget("clothing", CLOTHING),
        ),
        runtime_factory=_factory(script),
    )

    assert [pack.name for pack in report.packs] == ["electronics", "clothing"]
    assert report.overall.cases == 2
    assert report.packs[0].pack_hash != report.packs[1].pack_hash
