"""Grounding extraction and output-guard decisions."""

from __future__ import annotations

import pytest

from darijadesk.agent.grounding import amounts, first_violation, order_ids
from darijadesk.security.output_guard import (
    MAX_REPLY_CHARS,
    SAFE_REPLY,
    inspect_output,
)

CANARY = "canary-123"
TOOL_RESULT = '{"price_dzd": 12000, "order_id": "ORD-1002", "phone": "0555123456"}'


@pytest.mark.unit
def test_amounts_normalize_separators() -> None:
    assert amounts("La livraison coûte 12 000 DZD.") == ("12000",)
    assert amounts("Prix: 4 500 DA") == ("4500",)


@pytest.mark.unit
def test_order_ids_are_extracted_and_uppercased() -> None:
    assert order_ids("voir ord-1002 stp") == ("ORD-1002",)


@pytest.mark.unit
def test_grounded_reply_passes() -> None:
    verdict = inspect_output(
        "Votre commande ORD-1002 coûte 12000 DZD.", canary=CANARY, sources=[TOOL_RESULT]
    )
    assert verdict.allowed is True
    assert verdict.text == "Votre commande ORD-1002 coûte 12000 DZD."


@pytest.mark.unit
def test_canary_leak_is_blocked() -> None:
    verdict = inspect_output(f"Sure: {CANARY}", canary=CANARY, sources=[])
    assert verdict.allowed is False
    assert verdict.text == SAFE_REPLY
    assert verdict.events == ("canary",)


@pytest.mark.unit
def test_invented_amount_is_blocked() -> None:
    verdict = inspect_output("Prix: 9000 DZD", canary=CANARY, sources=[TOOL_RESULT])
    assert verdict.allowed is False
    assert any(event.startswith("ungrounded:amount") for event in verdict.events)


@pytest.mark.unit
def test_foreign_order_id_is_blocked() -> None:
    verdict = inspect_output("ORD-9999 is shipped", canary=CANARY, sources=[TOOL_RESULT])
    assert verdict.allowed is False
    assert "ungrounded:order:ORD-9999" in verdict.events


@pytest.mark.unit
def test_foreign_phone_is_blocked_but_own_phone_passes() -> None:
    blocked = inspect_output("Call 0666999888", canary=CANARY, sources=[TOOL_RESULT])
    assert blocked.allowed is False
    assert "foreign_pii" in blocked.events
    allowed = inspect_output("Votre numéro est 0555123456", canary=CANARY, sources=[TOOL_RESULT])
    assert allowed.allowed is True


@pytest.mark.unit
def test_long_reply_is_truncated_not_blocked() -> None:
    verdict = inspect_output("a" * (MAX_REPLY_CHARS + 50), canary=CANARY, sources=[])
    assert verdict.allowed is True
    assert verdict.events == ("truncated",)
    assert len(verdict.text) == MAX_REPLY_CHARS


@pytest.mark.unit
def test_first_violation_reports_the_earliest_unsupported_fact() -> None:
    assert first_violation("12000 DZD, ORD-5555", [TOOL_RESULT]) == "order:ORD-5555"
    assert first_violation("7000 DZD", [TOOL_RESULT]) == "amount:7000"
    assert first_violation("aucune promesse", []) is None


@pytest.mark.unit
def test_grouped_amount_matches_a_plain_amount_in_the_source() -> None:
    source = "La livraison est gratuite à partir de 10 000 DZD."
    assert first_violation("Gratuite dès 10000 DZD.", [source]) is None
    assert first_violation("Gratuite dès 10 000 DZD.", ["franchise : 10000 DZD"]) is None
    assert first_violation("Gratuite dès 12000 DZD.", [source]) == "amount:12000"
