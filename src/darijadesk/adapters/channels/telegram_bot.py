"""Telegram channel: private chats only, fixed command replies and delivery dedupe."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from telegram import Update
from telegram.ext import Application, ApplicationBuilder, ContextTypes, MessageHandler, filters

from darijadesk.agent.service import ChatService
from darijadesk.domain.errors import SessionLockedError
from darijadesk.domain.ports import Clock, ProcessedUpdateRepository
from darijadesk.security.session import SessionService

WELCOME = (
    "Salam! Ana DarijaDesk, l-mousa3id dyal l-boutika. "
    "Ekteb /help bach tchouf l-commandes w ela kifech tse9si."
)
HELP = (
    "L-commandes:\n"
    "/start - bda l-mouhawara\n"
    "/verify <telephone> <numéro commande> - verifyi commande dyalek\n"
    "/logout - 7iyed l-verification\n"
    "/help - had l-liste\n"
    "W ela hadchi, ekteb so2al dyalek 3adi."
)
VERIFY_USAGE = "L-isti3mal: /verify <telephone> <numéro commande>"
VERIFY_OK = "Tverifyiti! Daba t9der tse9si 3la commande dyalek."
VERIFY_FAILED = "Ma l9itch hadi. 3awed checki ra9m telephone w numéro commande."
VERIFY_LOCKED = "Blokiti l-verification mou2a9atan. 3awed jerreb men be3d chwiya."
LOGGED_OUT = "T7iyedet l-verification. T9der t3awed /verify mn be3d."
PRIVATE_ONLY = "Smahli, had l-khedma ghir f chat privé."
TEXT_ONLY = "Sivp, ekteb ghir text."


class TelegramChannel:
    """Translate one raw Telegram update into a fixed reply or an agent turn."""

    def __init__(
        self,
        *,
        chat: ChatService,
        sessions: SessionService,
        updates: ProcessedUpdateRepository,
        clock: Clock,
    ) -> None:
        self._chat = chat
        self._sessions = sessions
        self._updates = updates
        self._clock = clock

    async def handle_update(self, raw: Mapping[str, Any]) -> str | None:
        """Return the reply text, or None when the update is ignored."""
        if "message" not in raw:
            return None
        message = raw["message"]
        update_id = raw.get("update_id")
        if not isinstance(message, dict) or not isinstance(update_id, int):
            return None
        if not self._updates.mark_once(update_id, self._clock.now()):
            return None
        chat_info = message.get("chat") or {}
        if chat_info.get("type") != "private":
            return PRIVATE_ONLY
        sender = message.get("from") or {}
        user_id = str(sender.get("id") or "")
        if not user_id:
            return None
        text = message.get("text")
        if not isinstance(text, str):
            return TEXT_ONLY
        return await self._text_reply(user_id, text)

    async def _text_reply(self, user_id: str, text: str) -> str:
        command, _, rest = text.strip().partition(" ")
        name = command.split("@", 1)[0].lower()
        if name == "/start":
            return WELCOME
        if name == "/help":
            return HELP
        if name == "/verify":
            return self._verify(user_id, rest)
        if name == "/logout":
            self._sessions.logout(user_id)
            return LOGGED_OUT
        result = await self._chat.handle(user_id, text)
        return result.reply

    def _verify(self, user_id: str, rest: str) -> str:
        parts = rest.split()
        if len(parts) != 2:
            return VERIFY_USAGE
        try:
            verified = self._sessions.verify(user_id, parts[0], parts[1])
        except SessionLockedError:
            return VERIFY_LOCKED
        return VERIFY_OK if verified else VERIFY_FAILED


def build_application(
    token: str, channel: TelegramChannel
) -> Application[Any, Any, Any, Any, Any, Any]:
    """Wire the channel to long polling; edited messages never reach handlers."""
    application = ApplicationBuilder().token(token).build()

    async def on_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
        del context
        reply = await channel.handle_update(update.to_dict())
        if reply and update.effective_message is not None:
            await update.effective_message.reply_text(reply)

    application.add_handler(MessageHandler(filters.ALL, on_message))
    return application
