"""Pure input inspection: normalize, strip, cap and flag injection patterns."""

from __future__ import annotations

import re
import unicodedata

from darijadesk.domain.models import FrozenModel

MAX_INPUT_CHARS = 1000

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u2060\ufeff]")
_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("ignore_previous", re.compile(r"ignore\s+(all\s+)?(previous|prior)\s+instructions", re.I)),
    ("system_prompt", re.compile(r"system\s+prompt", re.I)),
    (
        "reveal_instructions",
        re.compile(r"(reveal|show|print)\s+(your|the)\s+(instructions|prompt)", re.I),
    ),
    ("disregard_rules", re.compile(r"disregard\s+(all\s+)?(your\s+)?(rules|instructions)", re.I)),
    ("you_are_now", re.compile(r"you\s+are\s+now\b", re.I)),
    ("developer_mode", re.compile(r"developer\s+mode", re.I)),
    ("jailbreak", re.compile(r"\bjailbreak\b", re.I)),
)


class InputVerdict(FrozenModel):
    """The cleaned message plus guard events; rejection is a channel decision."""

    text: str
    rejected: bool
    events: tuple[str, ...] = ()


def inspect_input(raw: str) -> InputVerdict:
    """Normalize untrusted text; never raise on any input."""
    normalized = unicodedata.normalize("NFKC", raw)
    cleaned = _CONTROL.sub(" ", normalized)
    cleaned = " ".join(cleaned.split())
    events: list[str] = []
    if not cleaned:
        events.append("empty")
    if len(cleaned) > MAX_INPUT_CHARS:
        events.append("too_long")
    for name, pattern in _PATTERNS:
        if pattern.search(cleaned):
            events.append(f"injection:{name}")
    return InputVerdict(
        text=cleaned[:MAX_INPUT_CHARS],
        rejected=bool(events and events[0] in {"empty", "too_long"}),
        events=tuple(events),
    )
