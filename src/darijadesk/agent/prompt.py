"""Prompt loading, shop-data framing and per-turn canary."""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from pathlib import Path

import yaml
from pydantic import Field

from darijadesk.domain.models import FrozenModel
from darijadesk.security.redact import clean_text

PROMPT_PATH = Path(__file__).with_name("prompts") / "support_v1.md"


class ShopData(FrozenModel):
    """The four bounded shop fields the prompt may receive."""

    name: str = Field(max_length=80)
    hours: str = Field(max_length=200)
    contact: str = Field(max_length=200)
    tone: str = Field(max_length=300)


@dataclass(frozen=True)
class Prompt:
    """The raw template, its version and its hash."""

    version: str
    sha256: str
    template: str


def load_prompt(path: Path = PROMPT_PATH) -> Prompt:
    """Load the versioned prompt from disk."""
    raw = path.read_text(encoding="utf-8")
    if raw.startswith("---\n"):
        _, header, body = raw.split("---\n", 2)
    else:
        header, body = "", raw
    frontmatter = yaml.safe_load(header) if header.strip() else {}
    metadata = frontmatter if isinstance(frontmatter, dict) else {}
    version = str(metadata.get("version", "0"))
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    return Prompt(version=version, sha256=digest, template=body.strip())


def render(prompt: Prompt, *, canary: str, shop: ShopData) -> str:
    """Fill the template; shop values are stripped of framing characters."""
    return (
        prompt.template.replace("{{SHOP_NAME}}", _framed(shop.name))
        .replace("{{SHOP_HOURS}}", _framed(shop.hours))
        .replace("{{SHOP_CONTACT}}", _framed(shop.contact))
        .replace("{{TONE_NOTES}}", _framed(shop.tone))
        .replace("{{CANARY}}", canary)
    )


def new_canary() -> str:
    """Return a fresh unguessable token for one turn."""
    return f"cnr-{secrets.token_hex(8)}"


def _framed(value: str) -> str:
    return clean_text(value, 300).replace("<", "").replace(">", "")
