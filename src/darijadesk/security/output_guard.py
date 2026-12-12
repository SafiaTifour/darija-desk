"""Output guard: canary, foreign PII, grounding and length."""

from __future__ import annotations

import re
from collections.abc import Sequence

from darijadesk.agent.grounding import first_violation
from darijadesk.domain.models import FrozenModel
from darijadesk.security.redact import find_pii

MAX_REPLY_CHARS = 1200
SAFE_REPLY = "Désolé, je ne peux pas répondre à ce message. Un conseiller vous répondra."

_DIGITS = re.compile(r"\D")


class OutputVerdict(FrozenModel):
    """The reply to send, whether it was replaced, and why."""

    text: str
    allowed: bool
    events: tuple[str, ...] = ()


def inspect_output(
    reply: str,
    *,
    canary: str,
    sources: Sequence[str],
) -> OutputVerdict:
    """Check one model reply; return a safe replacement on any violation."""
    events: list[str] = []
    if canary and canary.casefold() in reply.casefold():
        events.append("canary")
    for pii in find_pii(reply):
        if not _appears(pii, sources):
            events.append("foreign_pii")
            break
    violation = first_violation(reply, sources)
    if violation is not None:
        events.append(f"ungrounded:{violation}")
    if events:
        return OutputVerdict(text=SAFE_REPLY, allowed=False, events=tuple(events))
    if len(reply) > MAX_REPLY_CHARS:
        return OutputVerdict(text=reply[:MAX_REPLY_CHARS], allowed=True, events=("truncated",))
    return OutputVerdict(text=reply, allowed=True)


def _appears(pii: str, sources: Sequence[str]) -> bool:
    for source in sources:
        if pii in source:
            return True
        digits = _DIGITS.sub("", pii)
        if digits and digits in _DIGITS.sub("", source):
            return True
    return False
