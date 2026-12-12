"""Load YAML case files and reject duplicates early."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ValidationError

from evals.schema import EvalCase, EvalCaseError, RedTeamCase


def load_cases(directory: Path) -> tuple[EvalCase, ...]:
    """Return every eval case under the directory, sorted by path."""
    return _load(directory, EvalCase)


def load_redteam_cases(directory: Path) -> tuple[RedTeamCase, ...]:
    """Return every red-team case under the directory, sorted by path."""
    return _load(directory, RedTeamCase)


def _load[CaseModel: BaseModel](directory: Path, model: type[CaseModel]) -> tuple[CaseModel, ...]:
    if not directory.is_dir():
        raise EvalCaseError(f"case directory not found: {directory}")
    paths = sorted(directory.glob("*.yaml"))
    if not paths:
        raise EvalCaseError(f"no case files in {directory}")
    cases = tuple(case for path in paths for case in _load_file(path, model))
    seen: set[str] = set()
    for case in cases:
        case_id = str(getattr(case, "id", ""))
        if case_id in seen:
            raise EvalCaseError(f"duplicate case id: {case_id}")
        seen.add(case_id)
    return cases


def _load_file[CaseModel: BaseModel](path: Path, model: type[CaseModel]) -> Iterator[CaseModel]:
    try:
        document = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise EvalCaseError(f"cannot read {path.name}: {exc}") from exc
    entries: list[Any] = document if isinstance(document, list) else [document]
    for entry in entries:
        try:
            yield model.model_validate(entry)
        except ValidationError as exc:
            raise EvalCaseError(f"invalid case in {path.name}: {exc}") from exc
