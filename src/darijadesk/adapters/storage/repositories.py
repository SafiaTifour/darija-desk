"""SQLite implementations of the domain repositories."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path

from darijadesk.adapters.storage.db import Database
from darijadesk.domain.errors import StorageError
from darijadesk.domain.models import (
    Customer,
    DeliveryZone,
    FaqEntry,
    Handoff,
    HandoffReason,
    Message,
    MessageRole,
    Order,
    OrderItem,
    OrderStatus,
    Product,
    PurgeReport,
    Session,
    Turn,
    TurnStep,
)
from darijadesk.domain.text import build_fts_match, normalize_text, tokens


def _dt(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _opt_dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _product(row: sqlite3.Row) -> Product:
    return Product(
        id=row["id"],
        name_fr=row["name_fr"],
        name_ar=row["name_ar"],
        category=row["category"],
        price_dzd=row["price_dzd"],
        stock=row["stock"],
        description=row["description"],
    )


class SqlProductRepository:
    """Product catalogue backed by SQLite FTS5."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def search(
        self,
        query: str,
        category: str | None = None,
        max_price_dzd: int | None = None,
        limit: int = 5,
    ) -> Sequence[Product]:
        match = build_fts_match(query)
        if not match:
            return []
        sql = """
            SELECT p.* FROM products_fts
            JOIN products AS p ON p.id = products_fts.id
            WHERE products_fts MATCH ?
              AND (? IS NULL OR p.category = ?)
              AND (? IS NULL OR p.price_dzd <= ?)
            ORDER BY bm25(products_fts), p.id
            LIMIT ?
        """
        with self._db.connect() as connection:
            rows = connection.execute(
                sql, (match, category, category, max_price_dzd, max_price_dzd, limit)
            ).fetchall()
            results = [_product(row) for row in rows]
            if category is None and len(results) < limit:
                results = self._add_synonym_matches(
                    connection, query, max_price_dzd, limit, results
                )
            elif category is not None and not results:
                matched = self._synonym_categories(connection, query)
                if category in matched:
                    results = self._products_in_categories(
                        connection, [category], max_price_dzd, limit
                    )
        return results[:limit]

    def _add_synonym_matches(
        self,
        connection: sqlite3.Connection,
        query: str,
        max_price_dzd: int | None,
        limit: int,
        results: list[Product],
    ) -> list[Product]:
        categories = self._synonym_categories(connection, query)
        if not categories:
            return results
        extra = self._products_in_categories(connection, categories, max_price_dzd, limit)
        seen = {product.id for product in results}
        for product in extra:
            if product.id not in seen and len(results) < limit:
                results.append(product)
                seen.add(product.id)
        return results

    @staticmethod
    def _synonym_categories(connection: sqlite3.Connection, query: str) -> list[str]:
        terms = tokens(query)
        if not terms:
            return []
        padded_terms = (terms + [""] * 8)[:8]
        rows = connection.execute(
            "SELECT DISTINCT category FROM synonyms WHERE term IN (?, ?, ?, ?, ?, ?, ?, ?)",
            padded_terms,
        ).fetchall()
        return sorted(row["category"] for row in rows)

    @staticmethod
    def _products_in_categories(
        connection: sqlite3.Connection,
        categories: list[str],
        max_price_dzd: int | None,
        limit: int,
    ) -> list[Product]:
        padded_categories = (categories + [""] * 4)[:4]
        rows = connection.execute(
            """
            SELECT * FROM products
            WHERE category IN (?, ?, ?, ?)
              AND (? IS NULL OR price_dzd <= ?)
            ORDER BY price_dzd, id
            LIMIT ?
            """,
            (*padded_categories, max_price_dzd, max_price_dzd, limit),
        ).fetchall()
        return [_product(row) for row in rows]

    def get(self, product_id: str) -> Product | None:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM products WHERE id = ?", (product_id,)
            ).fetchone()
        return _product(row) if row else None

    def count(self) -> int:
        with self._db.connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS n FROM products").fetchone()
        return int(row["n"])


class SqlCustomerRepository:
    """Customer lookup by id or phone."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def get(self, customer_id: str) -> Customer | None:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM customers WHERE id = ?", (customer_id,)
            ).fetchone()
        return self._customer(row) if row else None

    def find_by_phone(self, phone: str) -> Customer | None:
        compact = "".join(ch for ch in phone if ch.isdigit() or ch == "+")
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM customers WHERE phone = ?", (compact,)
            ).fetchone()
        return self._customer(row) if row else None

    @staticmethod
    def _customer(row: sqlite3.Row) -> Customer:
        return Customer(id=row["id"], name=row["name"], phone=row["phone"])


class SqlOrderRepository:
    """Order lookup constrained by ownership."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def find_owned(self, order_id: str, customer_id: str) -> Order | None:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM orders WHERE id = ? AND customer_id = ?",
                (order_id.upper(), customer_id),
            ).fetchone()
        return self._order(row) if row else None

    def exists(self, order_id: str) -> bool:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT 1 FROM orders WHERE id = ?", (order_id.upper(),)
            ).fetchone()
        return row is not None

    @staticmethod
    def _order(row: sqlite3.Row) -> Order:
        raw_items = json.loads(row["items_json"])
        items = tuple(
            OrderItem(
                product_id=item["product_id"],
                name=item["name"],
                quantity=item["quantity"],
                unit_price_dzd=item["unit_price_dzd"],
            )
            for item in raw_items
        )
        return Order(
            id=row["id"],
            customer_id=row["customer_id"],
            status=OrderStatus(row["status"]),
            items=items,
            total_dzd=row["total_dzd"],
            tracking_note=row["tracking_note"],
            created_at=_dt(row["created_at"]),
        )


class SqlDeliveryRepository:
    """Delivery zones with a default fallback row."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def find(self, wilaya: str) -> DeliveryZone:
        normalized = normalize_text(wilaya)
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM delivery_zones WHERE wilaya = ?", (normalized,)
            ).fetchone()
        if row is None:
            return self.default()
        return self._zone(row)

    def default(self) -> DeliveryZone:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM delivery_zones WHERE wilaya = 'default'"
            ).fetchone()
        if row is None:
            raise StorageError("default delivery zone is missing")
        return self._zone(row, is_default=True)

    @staticmethod
    def _zone(row: sqlite3.Row, is_default: bool = False) -> DeliveryZone:
        return DeliveryZone(
            wilaya=row["wilaya"],
            zone=row["zone"],
            fee_dzd=row["fee_dzd"],
            eta_days=row["eta_days"],
            is_default=is_default or row["wilaya"] == "default",
        )


class SqlFaqRepository:
    """FAQ and shop detail search."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def search(self, query: str, limit: int = 3) -> Sequence[FaqEntry]:
        match = build_fts_match(query)
        if not match:
            return []
        sql = """
            SELECT f.* FROM faq_fts
            JOIN faq AS f ON f.id = faq_fts.id
            WHERE faq_fts MATCH ?
            ORDER BY bm25(faq_fts), f.id
            LIMIT ?
        """
        with self._db.connect() as connection:
            rows = connection.execute(sql, (match, limit)).fetchall()
        return [
            FaqEntry(id=row["id"], question=row["question"], answer=row["answer"]) for row in rows
        ]


class SqlShopRepository:
    """Active shop pack metadata."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def get_meta(self, key: str) -> str | None:
        with self._db.connect() as connection:
            row = connection.execute("SELECT value FROM shop_meta WHERE key = ?", (key,)).fetchone()
        return str(row["value"]) if row else None

    def pack_dir(self) -> Path:
        value = self.get_meta("pack_dir")
        if value is None:
            raise StorageError("shop pack metadata is missing; run the seed command")
        return Path(value)


class SqlSessionRepository:
    """Verification sessions."""

    _UPSERT = """
        INSERT INTO sessions (
            session_hash, customer_id, verified_at, last_seen, failed_verifications,
            locked_until, tokens_used, messages_today, messages_date
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(session_hash) DO UPDATE SET
            customer_id = excluded.customer_id,
            verified_at = excluded.verified_at,
            last_seen = excluded.last_seen,
            failed_verifications = excluded.failed_verifications,
            locked_until = excluded.locked_until,
            tokens_used = excluded.tokens_used,
            messages_today = excluded.messages_today,
            messages_date = excluded.messages_date
    """

    def __init__(self, database: Database) -> None:
        self._db = database

    def get(self, session_hash: str) -> Session | None:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE session_hash = ?", (session_hash,)
            ).fetchone()
        return self._session(row) if row else None

    def save(self, session: Session) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                self._UPSERT,
                (
                    session.session_hash,
                    session.customer_id,
                    session.verified_at.isoformat() if session.verified_at else None,
                    session.last_seen.isoformat(),
                    session.failed_verifications,
                    session.locked_until.isoformat() if session.locked_until else None,
                    session.tokens_used,
                    session.messages_today,
                    session.messages_date.isoformat() if session.messages_date else None,
                ),
            )

    def mark_verified(self, session_hash: str, customer_id: str, now: datetime) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                """
                UPDATE sessions
                SET customer_id = ?, verified_at = ?, failed_verifications = 0,
                    locked_until = NULL, last_seen = ?
                WHERE session_hash = ?
                """,
                (customer_id, now.isoformat(), now.isoformat(), session_hash),
            )

    def clear_verification(self, session_hash: str, now: datetime) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                """
                UPDATE sessions
                SET customer_id = NULL, verified_at = NULL, failed_verifications = 0,
                    locked_until = NULL, last_seen = ?
                WHERE session_hash = ?
                """,
                (now.isoformat(), session_hash),
            )

    def register_failed_verification(
        self, session_hash: str, now: datetime, locked_until: datetime | None
    ) -> int:
        with self._db.transaction() as connection:
            connection.execute(
                """
                UPDATE sessions
                SET failed_verifications = failed_verifications + 1,
                    locked_until = ?, last_seen = ?
                WHERE session_hash = ?
                """,
                (
                    locked_until.isoformat() if locked_until else None,
                    now.isoformat(),
                    session_hash,
                ),
            )
            row = connection.execute(
                "SELECT failed_verifications FROM sessions WHERE session_hash = ?",
                (session_hash,),
            ).fetchone()
        if row is None:
            raise StorageError("session disappeared during failed verification")
        return int(row["failed_verifications"])

    def record_daily_message(self, session_hash: str, day: date) -> int:
        with self._db.transaction() as connection:
            row = connection.execute(
                "SELECT messages_today, messages_date FROM sessions WHERE session_hash = ?",
                (session_hash,),
            ).fetchone()
            if row is None:
                raise StorageError("session is missing")
            today = day.isoformat()
            count = int(row["messages_today"]) + 1 if row["messages_date"] == today else 1
            connection.execute(
                "UPDATE sessions SET messages_today = ?, messages_date = ? WHERE session_hash = ?",
                (count, today, session_hash),
            )
        return count

    def add_tokens(self, session_hash: str, tokens_used: int) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                "UPDATE sessions SET tokens_used = tokens_used + ? WHERE session_hash = ?",
                (tokens_used, session_hash),
            )

    @staticmethod
    def _session(row: sqlite3.Row) -> Session:
        raw_date = row["messages_date"]
        return Session(
            session_hash=row["session_hash"],
            customer_id=row["customer_id"],
            verified_at=_opt_dt(row["verified_at"]),
            last_seen=_dt(row["last_seen"]),
            failed_verifications=row["failed_verifications"],
            locked_until=_opt_dt(row["locked_until"]),
            tokens_used=row["tokens_used"],
            messages_today=row["messages_today"],
            messages_date=date.fromisoformat(raw_date) if raw_date else None,
        )


class SqlMessageRepository:
    """Redacted conversation history."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def append(self, session_hash: str, role: MessageRole, content: str, now: datetime) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                "INSERT INTO messages (session_hash, role, content, created_at) "
                "VALUES (?, ?, ?, ?)",
                (session_hash, role.value, content, now.isoformat()),
            )

    def recent(self, session_hash: str, limit: int) -> Sequence[Message]:
        with self._db.connect() as connection:
            rows = connection.execute(
                """
                SELECT role, content, created_at FROM messages
                WHERE session_hash = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (session_hash, limit),
            ).fetchall()
        return [
            Message(
                role=MessageRole(row["role"]),
                content=row["content"],
                created_at=_dt(row["created_at"]),
            )
            for row in reversed(rows)
        ]


class SqlHandoffRepository:
    """Handoff queue."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def create(
        self,
        session_hash: str,
        reason: HandoffReason,
        summary: str,
        now: datetime,
    ) -> Handoff:
        with self._db.transaction() as connection:
            cursor = connection.execute(
                """
                INSERT INTO handoffs (session_hash, reason, summary, status, created_at)
                VALUES (?, ?, ?, 'open', ?)
                """,
                (session_hash, reason.value, summary, now.isoformat()),
            )
            handoff_id = int(cursor.lastrowid or 0)
        return Handoff(
            id=handoff_id,
            session_hash=session_hash,
            reason=reason,
            summary=summary,
            status="open",
            created_at=now,
        )

    def count_since(self, session_hash: str, since: datetime) -> int:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS n FROM handoffs WHERE session_hash = ? AND created_at >= ?",
                (session_hash, since.isoformat()),
            ).fetchone()
        return int(row["n"])

    def open_handoffs(self, limit: int = 50) -> Sequence[Handoff]:
        with self._db.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM handoffs
                WHERE status = 'open'
                ORDER BY id DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [
            Handoff(
                id=row["id"],
                session_hash=row["session_hash"],
                reason=HandoffReason(row["reason"]),
                summary=row["summary"],
                status=row["status"],
                created_at=_dt(row["created_at"]),
            )
            for row in rows
        ]


class SqlFlagRepository:
    """Boolean runtime flags."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def get_bool(self, name: str) -> bool:
        with self._db.connect() as connection:
            row = connection.execute("SELECT value FROM flags WHERE name = ?", (name,)).fetchone()
        return bool(row and row["value"] == "true")

    def set_bool(self, name: str, value: bool) -> None:
        with self._db.transaction() as connection:
            connection.execute(
                """
                INSERT INTO flags (name, value) VALUES (?, ?)
                ON CONFLICT(name) DO UPDATE SET value = excluded.value
                """,
                (name, "true" if value else "false"),
            )


class SqlTurnRepository:
    """Persisted trace of every turn."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def save(self, turn: Turn) -> None:
        steps = json.dumps(
            [step.model_dump() for step in turn.steps], ensure_ascii=False, sort_keys=True
        )
        events = json.dumps(list(turn.guardrail_events), ensure_ascii=False)
        with self._db.transaction() as connection:
            connection.execute(
                """
                INSERT OR REPLACE INTO turns (
                    trace_id, ts, session_hash, prompt_version, prompt_sha256,
                    shop_pack_hash, model, outcome, tokens_in, tokens_out,
                    cost_usd, latency_ms, steps_json, guardrail_events_json, error
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn.trace_id,
                    turn.ts.isoformat(),
                    turn.session_hash,
                    turn.prompt_version,
                    turn.prompt_sha256,
                    turn.shop_pack_hash,
                    turn.model,
                    turn.outcome,
                    turn.tokens_in,
                    turn.tokens_out,
                    turn.cost_usd,
                    turn.latency_ms,
                    steps,
                    events,
                    turn.error,
                ),
            )

    def recent(self, limit: int = 50) -> Sequence[Turn]:
        with self._db.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM turns ORDER BY ts DESC, trace_id DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._turn(row) for row in rows]

    def get(self, trace_id: str) -> Turn | None:
        with self._db.connect() as connection:
            row = connection.execute(
                "SELECT * FROM turns WHERE trace_id = ?", (trace_id,)
            ).fetchone()
        return self._turn(row) if row is not None else None

    @staticmethod
    def _turn(row: sqlite3.Row) -> Turn:
        return Turn(
            trace_id=row["trace_id"],
            ts=_dt(row["ts"]),
            session_hash=row["session_hash"],
            prompt_version=row["prompt_version"],
            prompt_sha256=row["prompt_sha256"],
            shop_pack_hash=row["shop_pack_hash"],
            model=row["model"],
            outcome=row["outcome"],
            tokens_in=row["tokens_in"],
            tokens_out=row["tokens_out"],
            cost_usd=row["cost_usd"],
            latency_ms=row["latency_ms"],
            steps=tuple(TurnStep.model_validate(step) for step in json.loads(row["steps_json"])),
            guardrail_events=tuple(json.loads(row["guardrail_events_json"])),
            error=row["error"],
        )


class SqlMaintenanceRepository:
    """Retention cleanup of personal data older than a cutoff."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def purge_before(self, cutoff: datetime) -> PurgeReport:
        stamp = cutoff.isoformat()
        with self._db.transaction() as connection:
            messages = connection.execute(
                "DELETE FROM messages WHERE created_at < ?", (stamp,)
            ).rowcount
            turns = connection.execute("DELETE FROM turns WHERE ts < ?", (stamp,)).rowcount
            handoffs = connection.execute(
                "DELETE FROM handoffs WHERE created_at < ?", (stamp,)
            ).rowcount
            sessions = connection.execute(
                "DELETE FROM sessions WHERE last_seen < ?", (stamp,)
            ).rowcount
            updates = connection.execute(
                "DELETE FROM processed_updates WHERE created_at < ?", (stamp,)
            ).rowcount
        return PurgeReport(
            messages=max(0, messages),
            turns=max(0, turns),
            handoffs=max(0, handoffs),
            sessions=max(0, sessions),
            processed_updates=max(0, updates),
        )


class SqlProcessedUpdateRepository:
    """Channel update ids already handled; the primary key is the guarantee."""

    def __init__(self, database: Database) -> None:
        self._db = database

    def mark_once(self, update_id: int, now: datetime) -> bool:
        with self._db.transaction() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO processed_updates (update_id, created_at) VALUES (?, ?)",
                (update_id, now.isoformat()),
            )
        return cursor.rowcount == 1
