"""Redaction and sanitization of untrusted text before it is stored or shown."""

from __future__ import annotations

import re

_ORDER_ID = re.compile(r"\bORD-\d{4,6}\b", re.IGNORECASE)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_PHONE = re.compile(
    r"(?<![\w+])(?:\+?213|0)[\s.\-]?[5-7](?:[\s.\-]?\d){8}(?!\d)"
    r"|(?<![\w])\+?\d{10,15}(?!\d)"
)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200b-\u200f\u2060\ufeff]")


def redact_pii(text: str) -> str:
    """Remove phone numbers and emails while keeping order ids for support context."""
    order_ids: list[str] = []

    def protect(match: re.Match[str]) -> str:
        order_ids.append(match.group(0))
        return f"\x00{len(order_ids) - 1}\x00"

    masked = _ORDER_ID.sub(protect, text)
    masked = _EMAIL.sub("[email]", masked)
    masked = _PHONE.sub("[phone]", masked)
    for index, order_id in enumerate(order_ids):
        masked = masked.replace(f"\x00{index}\x00", order_id)
    return masked


def find_pii(text: str) -> tuple[str, ...]:
    """Return every email and phone number found in the text."""
    return tuple(match.group(0) for match in _EMAIL.finditer(text)) + tuple(
        match.group(0) for match in _PHONE.finditer(text)
    )


def clean_text(text: str, limit: int = 300) -> str:
    """Strip control and zero-width characters, collapse whitespace and cap length."""
    cleaned = _CONTROL.sub(" ", text)
    cleaned = " ".join(cleaned.split())
    return cleaned[:limit]
