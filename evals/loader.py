"""Load YAML case files and reject duplicates early."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import yaml
from pydantic import ValidationError

from evals.schema import EvalCase, EvalCaseError


def load_cases(directory: Path) -> tuple[EvalCase, ...]:
    """Return every case file under the directory, sorted by path."""
    if not directory.is_dir():
        raise EvalCaseError(f"case directory not found: {directory}")
    paths = sorted(directory.glob("*.yaml"))
    if not paths:
        raise EvalCaseError(f"no case files in {directory}")
    cases = tuple(case for path in paths for case in _load_file(path))
    seen: set[str] = set()
    for case in cases:
        if case.id in seen:
            raise EvalCaseError(f"duplicate case id: {case.id}")
        seen.add(case.id)
    return cases


def _load_file(path: Path) -> Iterator[EvalCase]:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvalCaseError(f"cannot read {path.name}: {exc}") from exc
    entries = document if isinstance(document, list) else [document]
    for entry in entries:
        try:
            yield EvalCase.model_validate(entry)
        except ValidationError as exc:
            raise EvalCaseError(f"invalid case in {path.name}: {exc}") from exc
