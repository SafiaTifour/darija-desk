"""The source never hardcodes shop-owned content (SPEC 4.1)."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
import yaml

from support import CLOTHING_PACK_DIR, PACK_DIR, REPO_ROOT

SRC = REPO_ROOT / "src" / "darijadesk"


def _shop_strings(pack_dir: Path) -> set[str]:
    strings: set[str] = set()
    shop = yaml.safe_load((pack_dir / "shop.yaml").read_text(encoding="utf-8"))
    strings.add(str(shop["name"]))
    strings.add(str(shop["contact"]))
    with (pack_dir / "products.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            strings.add(row["name_fr"])
            strings.add(row["name_ar"])
    return {value for value in strings if len(value) > 4}


@pytest.mark.unit
def test_no_sample_pack_content_appears_in_src() -> None:
    sources = "\n".join(path.read_text(encoding="utf-8") for path in SRC.rglob("*.py"))
    for pack_dir in (PACK_DIR, CLOTHING_PACK_DIR):
        for value in _shop_strings(pack_dir):
            assert value not in sources, f"{value!r} from {pack_dir.name} leaked into src/"
