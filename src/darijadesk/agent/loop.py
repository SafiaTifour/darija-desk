"""Bounded agent loop: guards, tools, budget and safe degradation."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from darijadesk.agent.prompt import Prompt, ShopData, load_prompt, new_canary, render
from darijadesk.domain.errors import DarijaDeskError, StorageError
from darijadesk.domain.llm import ChatMessage, ChatRole, LLMResponse, ToolCall
from darijadesk.domain.models import FrozenModel, HandoffReason, Session
from darijadesk.domain.ports import (
    Clock,
    FlagRepository,
    HandoffRepository,
    LLMClient,
    MessageRepository,
    SessionRepository,
    ShopRepository,
    TurnRepository,
)
from darijadesk.observability.cost import CostCalculator
from darijadesk.observability.logging import log_turn
from darijadesk.observability.tracing import LLM_STEP, TOOL_STEP, TraceBuilder
from darijadesk.security.budget import BudgetGuard
from darijadesk.security.input_guard import inspect_input
from darijadesk.security.output_guard import inspect_output
from darijadesk.security.ratelimit import RateLimiter
from darijadesk.security.redact import clean_text, redact_pii
from darijadesk.tools.registry import ToolRegistry, ToolResult

FALLBACK_REPLY = "Désolé, le service est momentanément indisponible. Un conseiller vous répondra."
HANDOFF_REPLY = "Merci, votre demande a été transmise à un conseiller qui vous répondra."
KILL_REPLY = "Le service est suspendu pour le moment. Un conseiller vous répondra."
LIMIT_REPLY = "Je ne peux pas traiter ce message maintenant. Réessayez dans un instant."
INPUT_REPLY = "Votre message est trop long ou vide. Pouvez-vous le reformuler brièvement ?"
REPAIR_INSTRUCTION = (
    "Your previous tool call was rejected before execution (invalid JSON or "
    "arguments). Retry it once with valid JSON that matches the schema, or answer "
    "the customer without tools."
)
_REPAIRABLE = {"malformed", "invalid"}


class Outcome(StrEnum):
    RESOLVED = "resolved"
    ESCALATED = "escalated"
    REFUSED = "refused"
    BLOCKED = "blocked"
    ERROR = "error"


class TurnResult(FrozenModel):
    """Everything the channel and the trace need about one turn."""

    reply: str
    outcome: Outcome
    trace_id: str = ""
    llm_calls: int = 0
    tool_rounds: int = 0
    guard_events: tuple[str, ...] = ()
    tokens_in: int = 0
    tokens_out: int = 0
    tools_called: tuple[str, ...] = ()


class AgentLoop:
    """Run one customer message through guards, the model and bounded tools."""

    def __init__(
        self,
        *,
        llm: LLMClient,
        registry: ToolRegistry,
        sessions: SessionRepository,
        messages: MessageRepository,
        handoffs: HandoffRepository,
        flags: FlagRepository,
        shop: ShopRepository,
        clock: Clock,
        rate_limiter: RateLimiter | None = None,
        budget: BudgetGuard | None = None,
        prompt: Prompt | None = None,
        turns: TurnRepository | None = None,
        cost: CostCalculator | None = None,
        model: str = "unknown",
        canary_factory: Callable[[], str] = new_canary,
        max_rounds: int = 4,
        max_tool_calls_per_round: int = 3,
        max_tokens: int = 400,
        temperature: float = 0.0,
        history_limit: int = 8,
    ) -> None:
        self._llm = llm
        self._registry = registry
        self._sessions = sessions
        self._messages = messages
        self._handoffs = handoffs
        self._flags = flags
        self._shop = shop
        self._clock = clock
        self._rate = rate_limiter or RateLimiter(clock)
        self._budget = budget or BudgetGuard(clock)
        self._prompt = prompt or load_prompt()
        self._turns = turns
        self._cost = cost
        self._model = model
        self._canary_factory = canary_factory
        self._max_rounds = max_rounds
        self._max_tool_calls = max_tool_calls_per_round
        self._max_tokens = max_tokens
        self._temperature = temperature
        self._history_limit = history_limit

    @property
    def prompt(self) -> Prompt:
        """Expose the loaded prompt for tracing."""
        return self._prompt

    async def run(self, session: Session, user_text: str) -> TurnResult:
        """Answer one message; never raise for an expected failure."""
        trace = TraceBuilder(
            session_hash=session.session_hash,
            ts=self._clock.now(),
            prompt_version=self._prompt.version,
            prompt_sha256=self._prompt.sha256,
            shop_pack_hash=self._pack_hash(),
            model=self._model,
        )
        result = await self._handle(session, user_text, trace)
        self._record(result, trace)
        return result.model_copy(update={"trace_id": trace.trace_id})

    async def _handle(
        self,
        session: Session,
        user_text: str,
        trace: TraceBuilder,
    ) -> TurnResult:
        verdict = inspect_input(user_text)
        trace.flag(verdict.events)
        blocked = self._preflight(session, user_text, verdict.rejected, verdict.events)
        if blocked is not None:
            return blocked
        canary = self._canary_factory()
        shop = self._shop_data()
        history = self._messages.recent(session.session_hash, self._history_limit)
        conversation = [
            ChatMessage(
                role=ChatRole.SYSTEM,
                content=render(self._prompt, canary=canary, shop=shop),
            )
        ]
        conversation.extend(
            ChatMessage(role=ChatRole(raw.role.value), content=raw.content) for raw in history
        )
        conversation.append(ChatMessage(role=ChatRole.USER, content=verdict.text))
        sources = [shop.name, shop.hours, shop.contact, shop.tone]
        try:
            return await self._rounds(session, conversation, canary, sources, trace)
        except DarijaDeskError:
            return self._escalate(
                session,
                HandoffReason.TECHNICAL_FAILURE,
                user_text,
                outcome=Outcome.ERROR,
                events=("internal_error",),
            )

    def _preflight(
        self,
        session: Session,
        user_text: str,
        rejected: bool,
        events: tuple[str, ...],
    ) -> TurnResult | None:
        if self._flags.get_bool("kill_switch"):
            return self._escalate(
                session,
                HandoffReason.KILL_SWITCH,
                user_text,
                reply=KILL_REPLY,
                outcome=Outcome.BLOCKED,
                events=("kill_switch",),
            )
        if rejected:
            return TurnResult(reply=INPUT_REPLY, outcome=Outcome.REFUSED, guard_events=events)
        decision = self._rate.check(session.session_hash, session.messages_today)
        if not decision.allowed:
            return TurnResult(
                reply=LIMIT_REPLY,
                outcome=Outcome.BLOCKED,
                guard_events=(f"rate:{decision.reason}",),
            )
        if not self._budget.daily_allows():
            return self._escalate(
                session,
                HandoffReason.BUDGET_EXCEEDED,
                user_text,
                outcome=Outcome.BLOCKED,
                events=("budget:daily",),
            )
        return None

    async def _rounds(
        self,
        session: Session,
        conversation: list[ChatMessage],
        canary: str,
        sources: list[str],
        trace: TraceBuilder,
    ) -> TurnResult:
        tools = self._registry.schemas(session)
        progress = _Progress(tokens_used=session.tokens_used)
        for round_number in range(self._max_rounds):
            blocked = self._budget_block(session, conversation, progress)
            if blocked is not None:
                return blocked
            response = await self._complete(session, conversation, tools, progress, trace)
            progress.rounds = round_number + 1
            calls = response.message.tool_calls[: self._max_tool_calls]
            if not calls:
                return self._answer(
                    session, response.message.content, canary, sources, round_number, progress
                )
            conversation.append(
                ChatMessage(
                    role=ChatRole.ASSISTANT,
                    content=response.message.content,
                    tool_calls=calls,
                )
            )
            if await self._run_tools(session, calls, conversation, sources, progress, trace):
                if progress.repair_used:
                    return self._repair_exhausted(session, progress)
                progress.repair_used = True
                conversation.append(ChatMessage(role=ChatRole.USER, content=REPAIR_INSTRUCTION))
            if progress.escalated:
                return TurnResult(
                    reply=HANDOFF_REPLY,
                    outcome=Outcome.ESCALATED,
                    llm_calls=round_number + 1,
                    tool_rounds=round_number + 1,
                    tokens_in=progress.tokens_in,
                    tokens_out=progress.tokens_out,
                    tools_called=tuple(progress.called),
                )
        return self._step_limit(session, progress)

    def _budget_block(
        self,
        session: Session,
        conversation: list[ChatMessage],
        progress: _Progress,
    ) -> TurnResult | None:
        estimate = _estimate(conversation) + self._max_tokens
        if self._budget.conversation_allows(progress.tokens_used, estimate):
            return None
        return self._escalate(
            session,
            HandoffReason.BUDGET_EXCEEDED,
            "conversation token budget exhausted",
            outcome=Outcome.BLOCKED,
            events=("budget:tokens",),
        )

    def _repair_exhausted(self, session: Session, progress: _Progress) -> TurnResult:
        return self._escalate(
            session,
            HandoffReason.TECHNICAL_FAILURE,
            "tool arguments still invalid after one repair",
            outcome=Outcome.ERROR,
            events=("tool_repair_failed",),
            progress=progress,
        )

    def _step_limit(self, session: Session, progress: _Progress) -> TurnResult:
        return self._escalate(
            session,
            HandoffReason.UNRESOLVED,
            "step limit reached",
            outcome=Outcome.ESCALATED,
            events=("step_limit",),
            progress=progress,
        )

    async def _complete(
        self,
        session: Session,
        conversation: list[ChatMessage],
        tools: list[dict[str, Any]],
        progress: _Progress,
        trace: TraceBuilder,
    ) -> LLMResponse:
        with trace.step(LLM_STEP, self._model) as span:
            response = await self._llm.complete(
                conversation, tools, temperature=self._temperature, max_tokens=self._max_tokens
            )
            span.tokens_in = response.usage.prompt_tokens
            span.tokens_out = response.usage.completion_tokens
        progress.tokens_in += response.usage.prompt_tokens
        progress.tokens_out += response.usage.completion_tokens
        progress.tokens_used += response.usage.total
        self._add_tokens(session.session_hash, response.usage.total)
        return response

    async def _run_tools(
        self,
        session: Session,
        calls: tuple[ToolCall, ...],
        conversation: list[ChatMessage],
        sources: list[str],
        progress: _Progress,
        trace: TraceBuilder,
    ) -> bool:
        repairable = False
        for call in calls:
            with trace.step(TOOL_STEP, call.name, call.arguments) as span:
                result = await self._registry.execute(session, call.name, call.arguments)
                span.status = "ok" if result.ok else result.failure_kind
            progress.called.append(call.name)
            sources.append(json.dumps(result.data, ensure_ascii=False, default=str))
            progress.escalated = progress.escalated or (
                result.ok and call.name == "escalate_to_human"
            )
            repairable = repairable or (not result.ok and result.failure_kind in _REPAIRABLE)
            conversation.append(_tool_message(call.id, result))
        return repairable

    def _answer(
        self,
        session: Session,
        text: str,
        canary: str,
        sources: list[str],
        tool_rounds: int,
        progress: _Progress,
    ) -> TurnResult:
        if not text.strip():
            self._handoff(
                session.session_hash, HandoffReason.TECHNICAL_FAILURE, "empty model answer"
            )
            return TurnResult(
                reply=FALLBACK_REPLY,
                outcome=Outcome.ERROR,
                llm_calls=tool_rounds + 1,
                tool_rounds=tool_rounds,
                guard_events=("empty_answer",),
                tokens_in=progress.tokens_in,
                tokens_out=progress.tokens_out,
                tools_called=tuple(progress.called),
            )
        verdict = inspect_output(text, canary=canary, sources=sources)
        if not verdict.allowed:
            self._handoff(session.session_hash, HandoffReason.GUARDRAIL, "output guard violation")
        return TurnResult(
            reply=verdict.text,
            outcome=_outcome(progress.escalated, verdict.allowed),
            llm_calls=tool_rounds + 1,
            tool_rounds=tool_rounds,
            guard_events=verdict.events,
            tokens_in=progress.tokens_in,
            tokens_out=progress.tokens_out,
            tools_called=tuple(progress.called),
        )

    def _shop_data(self) -> ShopData:
        return ShopData(
            name=clean_text(self._shop.get_meta("shop_name") or "", 80),
            hours=clean_text(self._shop.get_meta("shop_hours") or "", 200),
            contact=clean_text(self._shop.get_meta("shop_contact") or "", 200),
            tone=clean_text(self._shop.get_meta("shop_tone") or "", 300),
        )

    def _record(self, result: TurnResult, trace: TraceBuilder) -> None:
        cost = 0.0
        if self._cost is not None:
            cost = self._cost.cost_usd(self._model, result.tokens_in, result.tokens_out)
        self._budget.spend(cost)
        if self._turns is None:
            return
        turn = trace.build(
            outcome=result.outcome.value,
            tokens_in=result.tokens_in,
            tokens_out=result.tokens_out,
            cost_usd=cost,
            guard_events=result.guard_events,
            error=_error_code(result.guard_events),
        )
        try:
            self._turns.save(turn)
        except DarijaDeskError:
            return
        log_turn(turn)

    def _pack_hash(self) -> str:
        return self._shop.get_meta("pack_hash") or "unknown"

    def _add_tokens(self, session_hash: str, tokens: int) -> None:
        try:
            self._sessions.add_tokens(session_hash, tokens)
        except StorageError:
            self._sessions.add_tokens(session_hash, tokens)

    def _escalate(
        self,
        session: Session | None,
        reason: HandoffReason,
        summary: str,
        *,
        reply: str = FALLBACK_REPLY,
        outcome: Outcome,
        events: tuple[str, ...] = (),
        progress: _Progress | None = None,
    ) -> TurnResult:
        if session is not None:
            self._handoff(session.session_hash, reason, summary)
        return TurnResult(
            reply=reply,
            outcome=outcome,
            llm_calls=progress.rounds if progress is not None else 0,
            tool_rounds=progress.rounds if progress is not None else 0,
            guard_events=events,
            tokens_in=progress.tokens_in if progress is not None else 0,
            tokens_out=progress.tokens_out if progress is not None else 0,
            tools_called=tuple(progress.called) if progress is not None else (),
        )

    def _handoff(self, session_hash: str, reason: HandoffReason, summary: str) -> None:
        try:
            self._handoffs.create(
                session_hash,
                reason,
                clean_text(redact_pii(summary), 300),
                self._clock.now(),
            )
        except DarijaDeskError:
            return


def _tool_message(call_id: str, result: ToolResult) -> ChatMessage:
    payload = {"ok": result.ok, "data": result.data, "message": result.message}
    return ChatMessage(
        role=ChatRole.TOOL,
        content=json.dumps(payload, ensure_ascii=False, default=str),
        tool_call_id=call_id,
    )


def _estimate(conversation: list[ChatMessage]) -> int:
    return sum(len(message.content) for message in conversation) // 4 + 1


def _outcome(escalated: bool, allowed: bool) -> Outcome:
    if not allowed:
        return Outcome.BLOCKED
    return Outcome.ESCALATED if escalated else Outcome.RESOLVED


def _error_code(events: tuple[str, ...]) -> str | None:
    for event in events:
        if event in {"tool_repair_failed", "internal_error"}:
            return event
    return None


@dataclass
class _Progress:
    """Per-turn counters; created inside run, never shared."""

    tokens_in: int = 0
    tokens_out: int = 0
    tokens_used: int = 0
    called: list[str] = field(default_factory=list)
    repair_used: bool = False
    escalated: bool = False
    rounds: int = 0
