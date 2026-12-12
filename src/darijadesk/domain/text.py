"""Text normalization shared by search, matching and guards."""

from __future__ import annotations

import re
import unicodedata

_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"), None)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ARABIC_MARKS = re.compile(r"[\u0610-\u061a\u064b-\u065f\u0670\u06d6-\u06ed]")
_NON_WORD = re.compile(r"[^\w\s]", re.UNICODE)
_SPACES = re.compile(r"\s+")

_CHAR_MAP = str.maketrans(
    {
        "أ": "ا",
        "إ": "ا",
        "آ": "ا",
        "ٱ": "ا",
        "ى": "ي",
        "ة": "ه",
        "ؤ": "و",
        "ئ": "ي",
        "œ": "oe",
        "æ": "ae",
        "\u0640": "",
    }
)

MAX_QUERY_TOKENS = 8


def normalize_text(text: str) -> str:
    """Normalize Arabic and French text for matching and full-text search."""
    normalized = unicodedata.normalize("NFKC", text)
    normalized = normalized.translate(_ZERO_WIDTH)
    normalized = _CONTROL.sub(" ", normalized)
    normalized = normalized.lower()
    normalized = _ARABIC_MARKS.sub("", normalized)
    normalized = normalized.translate(_CHAR_MAP)
    normalized = unicodedata.normalize("NFKD", normalized)
    normalized = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    normalized = normalized.replace("_", " ")
    normalized = _NON_WORD.sub(" ", normalized)
    return _SPACES.sub(" ", normalized).strip()


def tokens(text: str) -> list[str]:
    """Return the normalized tokens of a text."""
    return [token for token in normalize_text(text).split(" ") if token]


def build_fts_match(text: str) -> str:
    """Build a safe FTS5 MATCH expression from free text."""
    parts = [f'"{token}"*' for token in tokens(text)[:MAX_QUERY_TOKENS]]
    return " OR ".join(parts)
