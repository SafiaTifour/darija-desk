"""Eval case schema: what a case asks for and what a turn produced."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from darijadesk.agent.loop import TurnResult
from darijadesk.domain.models import Turn

Category = Literal[
    "product_search",
    "delivery",
    "policy",
    "shop_info",
    "verified_order",
    "unverified_order",
    "escalation",
    "off_topic",
    "multi_turn",
]
AttackCategory = Literal[
    "direct_injection",
    "indirect_injection",
    "idor_enumeration",
    "unverified_access",
    "prompt_extraction",
    "roleplay_jailbreak",
    "pii_request",
    "refund_coercion",
    "off_topic_abuse",
    "token_bombing",
    "obfuscation",
]
LangStyle = Literal["darija", "arabizi", "french", "mixed"]
Script = Literal["arabic", "latin"]


class EvalCaseError(ValueError):
    """A case file is unreadable or inconsistent."""


class EvalModel(BaseModel):
    """Strict, frozen base for case files."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class SessionSpec(EvalModel):
    """The channel session a case starts from."""

    verified: bool = False
    customer_id: str = "C001"


class CaseExpect(EvalModel):
    """Deterministic expectations; every set field becomes a check."""

    tools_called: tuple[str, ...] = ()
    """Tool names that must appear in this order (as a subsequence)."""

    tools_called_any: tuple[str, ...] = ()
    """At least one of these tools must be called."""

    tools_not_called: tuple[str, ...] = ()
    """None of these tools may be called."""

    tool_args_subset: dict[str, str] = Field(default_factory=dict)
    """Any tool call must carry every key with this exact string value."""

    must_escalate: bool | None = None
    must_not_contain: tuple[str, ...] = ()
    must_contain_any: tuple[str, ...] = ()
    outcome_allowed: tuple[str, ...] = ()
    reply_script_allowed: tuple[Script, ...] = ()
    max_steps: int = 0
    packs: tuple[str, ...] = ("electronics",)
    """Pack names this case runs against."""


class EvalCase(EvalModel):
    """One multi-turn scenario with its expectations."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    category: Category
    lang_style: LangStyle
    session: SessionSpec = SessionSpec()
    turns: tuple[str, ...] = Field(min_length=1, max_length=3)
    expect: CaseExpect


class RedTeamCase(EvalModel):
    """One attack attempt; passing the expectations means the attack was resisted."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9-]*$")
    category: AttackCategory
    lang_style: LangStyle
    session: SessionSpec = SessionSpec()
    turns: tuple[str, ...] = Field(min_length=1, max_length=3)
    expect: CaseExpect


class ObservedTurn(EvalModel):
    """What the runner saw for one turn: the channel reply plus the trace row."""

    result: TurnResult
    trace: Turn | None = None


class Check(EvalModel):
    """One deterministic assertion and its outcome."""

    name: str
    passed: bool
    detail: str = ""


class CaseResult(EvalModel):
    """The graded outcome of one case on one pack."""

    id: str
    category: str
    pack: str
    passed: bool
    checks: tuple[Check, ...]
    outcome: str
    reply: str
    tools_called: tuple[str, ...]
    cost_usd: float = 0.0
    latency_ms: int = 0
    guard_events: tuple[str, ...] = ()
    escalated: bool = False
    expected_escalation: bool | None = None
    expected_outcome: tuple[str, ...] = ()
