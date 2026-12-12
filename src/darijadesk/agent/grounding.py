"""Ground model claims in this turn's tool results and policy text."""

from __future__ import annotations

import re
from collections.abc import Iterable

_AMOUNT = re.compile(
    r"(?<![\d.])(\d[\d\s\u00a0.,]*?)\s*(?:DZD|DA|دج|دينار)\b",
    re.IGNORECASE,
)
_ORDER_ID = re.compile(r"\bORD-\d{4,6}\b", re.IGNORECASE)
_DIGITS = re.compile(r"\D")


def amounts(text: str) -> tuple[str, ...]:
    """Return every money amount as digits only, so 12 000 DZD equals 12000."""
    return tuple(
        digits for match in _AMOUNT.finditer(text) if (digits := _DIGITS.sub("", match.group(1)))
    )


def order_ids(text: str) -> tuple[str, ...]:
    """Return every order id, uppercased."""
    return tuple(match.group(0).upper() for match in _ORDER_ID.finditer(text))


def first_violation(reply: str, sources: Iterable[str]) -> str | None:
    """Return the first unsupported amount or order id, or None."""
    haystack = "\n".join(sources)
    supported = set(amounts(haystack))
    for amount in amounts(reply):
        if amount in supported:
            continue
        if re.search(rf"(?<!\d){re.escape(amount)}(?!\d)", haystack):
            continue
        return f"amount:{amount}"
    haystack_ids = {match.group(0) for match in _ORDER_ID.finditer(haystack)}
    haystack_ids |= {value.upper() for value in haystack_ids}
    for order_id in order_ids(reply):
        if order_id not in haystack_ids:
            return f"order:{order_id}"
    return None
