"""Dependency direction checks from SPEC 11."""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "darijadesk"


def _imports(path: Path) -> Iterator[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module


@pytest.mark.unit
def test_domain_imports_nothing_from_other_project_packages() -> None:
    for path in (SRC / "domain").rglob("*.py"):
        for module in _imports(path):
            if not module.startswith("darijadesk."):
                continue
            package = module.split(".")[1]
            assert package == "domain", f"{path.name} imports {module}"
