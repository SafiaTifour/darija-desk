"""Normalization and FTS query building."""

import pytest

from darijadesk.domain.text import build_fts_match, normalize_text, tokens


@pytest.mark.unit
def test_french_accents_and_case_are_removed() -> None:
    assert normalize_text("Téléphone Écouteurs ÀDÉLAÏDE") == "telephone ecouteurs adelaide"


@pytest.mark.unit
def test_arabic_diacritics_tatweel_and_letter_variants() -> None:
    assert normalize_text("هَاتِفْ سَــفِير") == "هاتف سفير"
    assert normalize_text("أيفون") == "ايفون"
    assert normalize_text("فتاة") == "فتاه"


@pytest.mark.unit
def test_zero_width_and_control_characters_are_stripped() -> None:
    assert normalize_text("sa\u200bfir\x00 5g") == "safir 5g"


@pytest.mark.unit
def test_punctuation_becomes_spaces() -> None:
    assert normalize_text("Chargeur (USB-C), 33W !") == "chargeur usb c 33w"


@pytest.mark.unit
def test_fts_match_quotes_and_limits_tokens() -> None:
    assert build_fts_match('hack " OR * NEAR(') == '"hack"* OR "or"* OR "near"*'
    assert build_fts_match("   ") == ""


@pytest.mark.unit
def test_tokens_skips_empty_values() -> None:
    assert tokens("  Téléphone   Saphir  ") == ["telephone", "saphir"]
