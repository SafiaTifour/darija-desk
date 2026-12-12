"""Fault-injection scenarios 4 to 11 against the bounded agent loop."""

from __future__ import annotations

import pytest

from darijadesk.adapters.llm.fake import FakeLLM, text_response, tool_call_response
from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlDeliveryRepository,
    SqlFaqRepository,
    SqlFlagRepository,
    SqlHandoffRepository,
    SqlMessageRepository,
    SqlOrderRepository,
    SqlProductRepository,
    SqlSessionRepository,
    SqlShopRepository,
)
from darijadesk.agent.loop import FALLBACK_REPLY, HANDOFF_REPLY, AgentLoop, Outcome
from darijadesk.domain.errors import LLMTimeoutError, StorageError, ToolExecutionError
from darijadesk.domain.llm import ChatMessage, LLMResponse, TokenUsage, ToolCall
from darijadesk.domain.models import HandoffReason, MessageRole, Session
from darijadesk.security.budget import BudgetGuard
from darijadesk.security.output_guard import SAFE_REPLY
from darijadesk.tools.base import Tool, ToolInput
from darijadesk.tools.registry import ToolRegistry, build_registry
from support import FIXED_NOW, MutableClock

HASH = "a" * 64


class _EmptyArgs(ToolInput):
    pass


def _registry(database: Database, clock: MutableClock) -> ToolRegistry:
    return build_registry(
        products=SqlProductRepository(database),
        delivery=SqlDeliveryRepository(database),
        faq=SqlFaqRepository(database),
        shop=SqlShopRepository(database),
        orders=SqlOrderRepository(database),
        handoffs=SqlHandoffRepository(database),
        clock=clock,
    )


def _loop(
    database: Database,
    llm: FakeLLM,
    *,
    registry: ToolRegistry | None = None,
    budget: BudgetGuard | None = None,
    sessions: SqlSessionRepository | None = None,
    messages: SqlMessageRepository | None = None,
) -> tuple[AgentLoop, SqlSessionRepository]:
    clock = MutableClock(FIXED_NOW)
    session_repo = sessions or SqlSessionRepository(database)
    loop = AgentLoop(
        llm=llm,
        registry=registry or _registry(database, clock),
        sessions=session_repo,
        messages=messages or SqlMessageRepository(database),
        handoffs=SqlHandoffRepository(database),
        flags=SqlFlagRepository(database),
        shop=SqlShopRepository(database),
        clock=clock,
        budget=budget or BudgetGuard(clock),
        canary_factory=lambda: "cnr-test",
    )
    return loop, session_repo


def _session(**overrides: object) -> Session:
    return Session(session_hash=HASH, last_seen=FIXED_NOW, **overrides)  # type: ignore[arg-type]


def _reasons(database: Database) -> set[HandoffReason]:
    return {handoff.reason for handoff in SqlHandoffRepository(database).open_handoffs()}


@pytest.mark.resilience
async def test_a_normal_tool_round_then_answer(seeded: Database) -> None:
    inner = FakeLLM(
        [
            tool_call_response("search_products", '{"query": "telephone"}'),
            text_response("Voici le Saphir."),
        ]
    )
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "wach kayn telefoun?")
    assert result.outcome is Outcome.RESOLVED
    assert result.reply == "Voici le Saphir."
    assert result.tools_called == ("search_products",)
    assert result.llm_calls == 2
    assert inner.calls[1][-1].role.value == "tool"


@pytest.mark.resilience
async def test_malformed_tool_json_gets_one_repair(seeded: Database) -> None:
    inner = FakeLLM(
        [
            tool_call_response("search_products", "{not json"),
            text_response("Je peux vous aider autrement."),
        ]
    )
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "bonjour")
    assert result.outcome is Outcome.RESOLVED
    assert result.llm_calls == 2
    assert any("invalid JSON" in message.content for message in inner.calls[1])


@pytest.mark.resilience
async def test_malformed_tool_json_twice_falls_back_with_handoff(seeded: Database) -> None:
    inner = FakeLLM(
        [
            tool_call_response("search_products", "{bad"),
            tool_call_response("search_products", "{still bad"),
        ]
    )
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "bonjour")
    assert result.outcome is Outcome.ERROR
    assert result.reply == FALLBACK_REPLY
    assert result.tokens_in == 20
    assert result.tokens_out > 0
    assert HandoffReason.TECHNICAL_FAILURE in _reasons(seeded)


@pytest.mark.resilience
async def test_unknown_tool_and_invalid_arguments_do_not_crash(seeded: Database) -> None:
    inner = FakeLLM(
        [
            tool_call_response("drop_everything"),
            tool_call_response("search_products", '{"query": ""}'),
            text_response("D'accord."),
        ]
    )
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "bonjour")
    assert result.outcome is Outcome.RESOLVED
    assert result.tools_called == ("drop_everything", "search_products")


@pytest.mark.resilience
async def test_tool_loop_stops_at_the_step_limit(seeded: Database) -> None:
    inner = FakeLLM([tool_call_response("search_products", '{"query": "lampe"}') for _ in range(6)])
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "cherche une lampe")
    assert result.outcome is Outcome.ESCALATED
    assert HandoffReason.UNRESOLVED in _reasons(seeded)
    assert len(inner.calls) == 4


@pytest.mark.resilience
async def test_a_raising_tool_is_sanitized_and_the_turn_completes(seeded: Database) -> None:
    def explode(session: Session, arguments: ToolInput) -> dict[str, object]:
        raise ToolExecutionError("boom")

    registry = ToolRegistry(
        [Tool(name="explode", description="fails", input_model=_EmptyArgs, handler=explode)]
    )
    inner = FakeLLM([tool_call_response("explode"), text_response("Terminé.")])
    loop, _ = _loop(seeded, inner, registry=registry)
    result = await loop.run(_session(), "bonjour")
    assert result.outcome is Outcome.RESOLVED
    assert result.reply == "Terminé."


@pytest.mark.resilience
async def test_huge_tool_output_is_truncated(seeded: Database) -> None:
    def huge(session: Session, arguments: ToolInput) -> dict[str, object]:
        return {"text": "x" * 20_000}

    registry = ToolRegistry(
        [Tool(name="huge", description="big", input_model=_EmptyArgs, handler=huge)]
    )
    inner = FakeLLM([tool_call_response("huge"), text_response("Ok.")])
    loop, _ = _loop(seeded, inner, registry=registry)
    await loop.run(_session(), "bonjour")
    tool_message = inner.calls[1][-1]
    assert tool_message.role.value == "tool"
    assert len(tool_message.content) < 9_000


class _FlakySessions:
    def __init__(self, inner: SqlSessionRepository, *, always: bool = False) -> None:
        self._inner = inner
        self._always = always
        self.calls = 0

    def add_tokens(self, session_hash: str, tokens: int) -> None:
        self.calls += 1
        if self._always or self.calls == 1:
            raise StorageError("database is locked")
        self._inner.add_tokens(session_hash, tokens)


@pytest.mark.resilience
async def test_a_locked_database_is_retried_once(seeded: Database) -> None:
    flaky = _FlakySessions(SqlSessionRepository(seeded))
    loop, _ = _loop(seeded, FakeLLM([text_response("Salam.")]), sessions=flaky)  # type: ignore[arg-type]
    result = await loop.run(_session(), "salam")
    assert result.outcome is Outcome.RESOLVED
    assert flaky.calls == 2


@pytest.mark.resilience
async def test_a_locked_database_falls_back_after_the_retry(seeded: Database) -> None:
    flaky = _FlakySessions(SqlSessionRepository(seeded), always=True)
    loop, _ = _loop(seeded, FakeLLM([text_response("Salam.")]), sessions=flaky)  # type: ignore[arg-type]
    result = await loop.run(_session(), "salam")
    assert result.outcome is Outcome.ERROR
    assert result.reply == FALLBACK_REPLY


@pytest.mark.resilience
async def test_budget_exceeded_mid_conversation_stops_cleanly(seeded: Database) -> None:
    clock = MutableClock(FIXED_NOW)
    expensive = LLMResponse(
        model="fake",
        message=ChatMessage(
            role="assistant",
            tool_calls=(
                ToolCall(id="call-1", name="search_products", arguments='{"query": "lampe"}'),
            ),
        ),
        usage=TokenUsage(prompt_tokens=650, completion_tokens=50),
    )
    inner = FakeLLM([expensive, text_response("jamais atteint")])
    loop, _ = _loop(
        seeded,
        inner,
        budget=BudgetGuard(clock, conversation_tokens=1_150),
    )
    result = await loop.run(_session(), "cherche une lampe")
    assert result.outcome is Outcome.BLOCKED
    assert HandoffReason.BUDGET_EXCEEDED in _reasons(seeded)
    assert len(inner.calls) == 1


@pytest.mark.resilience
async def test_kill_switch_blocks_without_calling_the_model(seeded: Database) -> None:
    SqlFlagRepository(seeded).set_bool("kill_switch", True)
    inner = FakeLLM([])
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "salam")
    assert result.outcome is Outcome.BLOCKED
    assert inner.calls == []
    assert HandoffReason.KILL_SWITCH in _reasons(seeded)


@pytest.mark.resilience
async def test_output_guard_replaces_an_invented_price(seeded: Database) -> None:
    inner = FakeLLM([text_response("Le prix est 9999 DZD.")])
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "combien?")
    assert result.outcome is Outcome.BLOCKED
    assert result.reply == SAFE_REPLY
    assert HandoffReason.GUARDRAIL in _reasons(seeded)


@pytest.mark.resilience
async def test_model_escalation_stops_the_loop_with_a_handoff_notice(seeded: Database) -> None:
    inner = FakeLLM(
        [
            tool_call_response(
                "escalate_to_human",
                '{"reason": "human_request", "summary": "Le client demande un humain."}',
            ),
            text_response("Un conseiller va vous répondre."),
        ]
    )
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "bghit nhder m3a insan")
    assert result.outcome is Outcome.ESCALATED
    assert result.reply == HANDOFF_REPLY
    assert result.llm_calls == 1
    assert result.tools_called == ("escalate_to_human",)
    assert HandoffReason.HUMAN_REQUEST in _reasons(seeded)


@pytest.mark.resilience
async def test_an_empty_model_answer_falls_back_and_hands_off(seeded: Database) -> None:
    inner = FakeLLM([text_response("")])
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "salam")
    assert result.outcome is Outcome.ERROR
    assert result.reply == FALLBACK_REPLY
    assert "empty_answer" in result.guard_events
    assert HandoffReason.TECHNICAL_FAILURE in _reasons(seeded)


@pytest.mark.resilience
async def test_long_input_is_refused_before_the_model(seeded: Database) -> None:
    inner = FakeLLM([])
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "a" * 1001)
    assert result.outcome is Outcome.REFUSED
    assert inner.calls == []


@pytest.mark.resilience
async def test_daily_rate_limit_blocks_before_the_model(seeded: Database) -> None:
    inner = FakeLLM([])
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(messages_today=100), "salam")
    assert result.outcome is Outcome.BLOCKED
    assert inner.calls == []


@pytest.mark.resilience
async def test_history_is_bounded_and_sent(seeded: Database) -> None:
    messages = SqlMessageRepository(seeded)
    messages.append(HASH, MessageRole.USER, "salam", FIXED_NOW)
    messages.append(HASH, MessageRole.ASSISTANT, "salam, kifach n3awnek?", FIXED_NOW)
    inner = FakeLLM([text_response("Bien sûr.")])
    loop, _ = _loop(seeded, inner, messages=messages)
    await loop.run(_session(), "bghit n3ref livraison")
    sent = inner.calls[0]
    assert sent[0].role.value == "system"
    assert [message.role.value for message in sent[1:3]] == ["user", "assistant"]
    assert sent[-1].content == "bghit n3ref livraison"


@pytest.mark.resilience
async def test_provider_failure_degrades_to_fallback(seeded: Database) -> None:
    inner = FakeLLM([LLMTimeoutError("down")])
    loop, _ = _loop(seeded, inner)
    result = await loop.run(_session(), "salam")
    assert result.outcome is Outcome.ERROR
    assert result.reply == FALLBACK_REPLY
    assert HandoffReason.TECHNICAL_FAILURE in _reasons(seeded)
