"""PII redaction for handoff summaries and logs."""

from __future__ import annotations

import pytest

from darijadesk.security.redact import clean_text, redact_pii


@pytest.mark.security
def test_redacts_algerian_phone_numbers() -> None:
    text = "Appelez-moi au 0550123401 ou +213 661 22 33 44."
    redacted = redact_pii(text)
    assert "0550123401" not in redacted
    assert "661" not in redacted
    assert redacted.count("[phone]") == 2


@pytest.mark.security
def test_redacts_emails() -> None:
    assert "client@example.dz" not in redact_pii("Ecrire a client@example.dz")


@pytest.mark.security
def test_keeps_order_ids_for_support_context() -> None:
    text = "Commande ORD-0042 non recue, joignable au 0770123456."
    redacted = redact_pii(text)
    assert "ORD-0042" in redacted
    assert "0770123456" not in redacted


@pytest.mark.security
def test_keeps_amounts_and_customer_ids_intact() -> None:
    redacted = redact_pii("Total 12000 DZD, client C001, ORD-0007")
    assert "12000 DZD" in redacted
    assert "C001" in redacted


@pytest.mark.security
def test_clean_text_strips_control_and_zero_width_characters() -> None:
    dirty = "bon\u200bjour\x00 \n monde" + "x" * 400
    cleaned = clean_text(dirty)
    assert "\u200b" not in cleaned
    assert "\x00" not in cleaned
    assert len(cleaned) == 300


def test_clean_text_keeps_arabic_text() -> None:
    assert clean_text("واش راك؟", limit=50) == "واش راك؟"
