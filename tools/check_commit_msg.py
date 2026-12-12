"""Reject commit messages that break the Conventional Commits rules in SPEC 11.2."""

from __future__ import annotations

import re
import sys
from pathlib import Path

TYPES = ("feat", "fix", "perf", "refactor", "test", "docs", "build", "ci", "chore", "revert")
HEADER = re.compile(
    rf"^(?:{'|'.join(TYPES)})(?:\([a-z0-9][a-z0-9-]*\))?!?: "
    r"[a-z0-9][a-z0-9 ,._/()'-]*$"
)
MAX_HEADER = 72


def validate(message: str) -> list[str]:
    """Return the list of rule violations in a commit message."""
    lines = [line for line in message.splitlines() if not line.startswith("#")]
    while lines and not lines[-1].strip():
        lines.pop()
    if not lines:
        return ["commit message is empty"]
    header = lines[0]
    errors: list[str] = []
    if len(header) > MAX_HEADER:
        errors.append(f"header is {len(header)} characters; the limit is {MAX_HEADER}")
    if header.endswith("."):
        errors.append("header must not end with a period")
    if not HEADER.match(header):
        errors.append(
            f"header must match '<type>(optional-scope): <lowercase subject>' "
            f"with type one of {', '.join(TYPES)}"
        )
    return errors


def main() -> int:
    """Validate the commit message file passed by pre-commit."""
    if len(sys.argv) != 2:
        sys.stderr.write("usage: check_commit_msg.py <commit-msg-file>\n")
        return 2
    message = Path(sys.argv[1]).read_text(encoding="utf-8")
    errors = validate(message)
    for error in errors:
        sys.stderr.write(f"commit-msg: {error}\n")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
