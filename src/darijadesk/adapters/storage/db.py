"""SQLite connection management."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from darijadesk.domain.errors import StorageError


class Database:
    """Owns the SQLite file and opens short-lived connections."""

    def __init__(self, path: Path) -> None:
        self._path = path

    @property
    def path(self) -> Path:
        """Return the database file path."""
        return self._path

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection with WAL, foreign keys and a busy timeout."""
        if str(self._path) != ":memory:":
            self._path.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(self._path, timeout=5.0)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 5000")
            connection.execute("PRAGMA journal_mode = WAL")
            yield connection
        finally:
            connection.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Open a connection wrapped in a transaction."""
        with self.connect() as connection:
            try:
                yield connection
                connection.commit()
            except sqlite3.Error as exc:
                connection.rollback()
                raise StorageError(str(exc)) from exc

    def initialize(self) -> None:
        """Create every table if it does not exist."""
        schema_path = Path(__file__).with_name("schema.sql")
        statements = schema_path.read_text(encoding="utf-8")
        with self.connect() as connection:
            connection.executescript(statements)
            connection.commit()
