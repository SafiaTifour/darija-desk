"""Turn orchestration shared by every channel."""

from __future__ import annotations

import asyncio

from darijadesk.agent.loop import AgentLoop, TurnResult
from darijadesk.domain.models import MessageRole, Session
from darijadesk.domain.ports import (
    Clock,
    MessageRepository,
    SessionRepository,
)
from darijadesk.security.redact import clean_text, redact_pii
from darijadesk.security.session import SessionService

MAX_USER_CHARS = 1000
MAX_REPLY_CHARS = 1200
MAX_HELD_LOCKS = 1024


class ChatService:
    """Load the session, run one turn and store the redacted exchange."""

    def __init__(
        self,
        *,
        loop: AgentLoop,
        sessions: SessionService,
        session_repo: SessionRepository,
        messages: MessageRepository,
        clock: Clock,
    ) -> None:
        self._loop = loop
        self._sessions = sessions
        self._session_repo = session_repo
        self._messages = messages
        self._clock = clock
        self._locks: dict[str, asyncio.Lock] = {}

    async def handle(self, channel_user_id: str, text: str) -> TurnResult:
        """Answer one customer message; messages from one user never interleave."""
        session_hash = self._sessions.session_hash(channel_user_id)
        async with self._lock_for(session_hash):
            session = self._sessions.begin(channel_user_id)
            session = self._count_message(session)
            result = await self._loop.run(session, text)
            self._store(session.session_hash, text, result.reply)
        return result

    def _count_message(self, session: Session) -> Session:
        day = self._clock.now().date()
        count = self._session_repo.record_daily_message(session.session_hash, day)
        return session.model_copy(update={"messages_today": count, "messages_date": day})

    def _store(self, session_hash: str, user_text: str, reply: str) -> None:
        now = self._clock.now()
        self._messages.append(
            session_hash,
            MessageRole.USER,
            redact_pii(clean_text(user_text, MAX_USER_CHARS)),
            now,
        )
        self._messages.append(
            session_hash,
            MessageRole.ASSISTANT,
            redact_pii(clean_text(reply, MAX_REPLY_CHARS)),
            now,
        )

    def _lock_for(self, session_hash: str) -> asyncio.Lock:
        lock = self._locks.get(session_hash)
        if lock is None:
            if len(self._locks) >= MAX_HELD_LOCKS:
                self._drop_idle_locks()
            lock = asyncio.Lock()
            self._locks[session_hash] = lock
        return lock

    def _drop_idle_locks(self) -> None:
        for key in [key for key, lock in self._locks.items() if not lock.locked()]:
            del self._locks[key]
