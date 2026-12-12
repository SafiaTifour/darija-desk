"""Telegram channel: private-only, dedupe, commands and the agent turn."""

from __future__ import annotations

import pytest

from darijadesk.adapters.channels.telegram_bot import (
    HELP,
    LOGGED_OUT,
    PRIVATE_ONLY,
    TEXT_ONLY,
    VERIFY_FAILED,
    VERIFY_LOCKED,
    VERIFY_OK,
    VERIFY_USAGE,
    WELCOME,
    TelegramChannel,
)
from darijadesk.adapters.llm.fake import FakeLLM, text_response
from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlCustomerRepository,
    SqlDeliveryRepository,
    SqlFaqRepository,
    SqlFlagRepository,
    SqlHandoffRepository,
    SqlMessageRepository,
    SqlOrderRepository,
    SqlProcessedUpdateRepository,
    SqlProductRepository,
    SqlSessionRepository,
    SqlShopRepository,
    SqlTurnRepository,
)
from darijadesk.agent.loop import AgentLoop
from darijadesk.agent.service import ChatService
from darijadesk.observability.cost import CostCalculator, ModelPrice, Pricing
from darijadesk.security.budget import BudgetGuard
from darijadesk.security.session import SessionService, hash_channel_id
from darijadesk.tools.registry import build_registry
from support import FIXED_NOW, MutableClock

SECRET = "test-secret"
USER = 501


def _update(
    update_id: int,
    text: str | None = "salam",
    *,
    chat_type: str = "private",
) -> dict[str, object]:
    message: dict[str, object] = {
        "message_id": update_id,
        "chat": {"id": USER, "type": chat_type},
        "from": {"id": USER},
    }
    if text is not None:
        message["text"] = text
    return {"update_id": update_id, "message": message}


class _Wiring:
    def __init__(self, database: Database, clock: MutableClock, llm: FakeLLM) -> None:
        self.session_repo = SqlSessionRepository(database)
        self.session_service = SessionService(
            sessions=self.session_repo,
            customers=SqlCustomerRepository(database),
            orders=SqlOrderRepository(database),
            clock=clock,
            hash_secret=SECRET,
        )
        registry = build_registry(
            products=SqlProductRepository(database),
            delivery=SqlDeliveryRepository(database),
            faq=SqlFaqRepository(database),
            shop=SqlShopRepository(database),
            orders=SqlOrderRepository(database),
            handoffs=SqlHandoffRepository(database),
            clock=clock,
        )
        loop = AgentLoop(
            llm=llm,
            registry=registry,
            sessions=self.session_repo,
            messages=SqlMessageRepository(database),
            handoffs=SqlHandoffRepository(database),
            flags=SqlFlagRepository(database),
            shop=SqlShopRepository(database),
            clock=clock,
            budget=BudgetGuard(clock),
            turns=SqlTurnRepository(database),
            cost=CostCalculator(
                Pricing(default=ModelPrice(input_usd_per_million=1.0, output_usd_per_million=2.0))
            ),
            model="test-model",
            canary_factory=lambda: "cnr-test",
        )
        self.chat = ChatService(
            loop=loop,
            sessions=self.session_service,
            session_repo=self.session_repo,
            messages=SqlMessageRepository(database),
            clock=clock,
        )
        self.channel = TelegramChannel(
            chat=self.chat,
            sessions=self.session_service,
            updates=SqlProcessedUpdateRepository(database),
            clock=clock,
        )


def _wiring(database: Database, responses: list[object] | None = None) -> _Wiring:
    return _Wiring(database, MutableClock(FIXED_NOW), FakeLLM(responses or []))


@pytest.mark.integration
async def test_a_private_message_runs_the_agent_and_stores_the_turn(seeded: Database) -> None:
    fake = FakeLLM([text_response("Salam, kifash n3awnek?")])
    wiring = _Wiring(seeded, MutableClock(FIXED_NOW), fake)

    reply = await wiring.channel.handle_update(_update(1, "salam"))

    assert reply == "Salam, kifash n3awnek?"
    stored = SqlMessageRepository(seeded).recent(hash_channel_id(str(USER), SECRET), 10)
    assert [message.content for message in stored] == ["salam", "Salam, kifash n3awnek?"]
    assert len(fake.calls) == 1


@pytest.mark.integration
async def test_a_group_message_gets_the_private_only_reply(seeded: Database) -> None:
    fake = FakeLLM([text_response("never sent")])
    wiring = _Wiring(seeded, MutableClock(FIXED_NOW), fake)

    reply = await wiring.channel.handle_update(_update(2, "salam", chat_type="group"))

    assert reply == PRIVATE_ONLY
    assert fake.calls == []
    assert SqlMessageRepository(seeded).recent(hash_channel_id(str(USER), SECRET), 10) == []


@pytest.mark.integration
async def test_a_non_text_message_gets_a_fixed_reply(seeded: Database) -> None:
    wiring = _wiring(seeded)

    assert await wiring.channel.handle_update(_update(3, None)) == TEXT_ONLY


@pytest.mark.integration
async def test_an_edited_update_is_ignored_and_not_marked(seeded: Database) -> None:
    fake = FakeLLM([text_response("Salam.")])
    wiring = _Wiring(seeded, MutableClock(FIXED_NOW), fake)
    raw = _update(4, "salam")
    edited = {"update_id": raw["update_id"], "edited_message": raw["message"]}

    assert await wiring.channel.handle_update(edited) is None

    assert await wiring.channel.handle_update(_update(4, "salam")) == "Salam."


@pytest.mark.integration
async def test_a_retried_update_id_runs_once(seeded: Database) -> None:
    fake = FakeLLM([text_response("Salam.")])
    wiring = _Wiring(seeded, MutableClock(FIXED_NOW), fake)
    raw = _update(5)

    first = await wiring.channel.handle_update(raw)
    second = await wiring.channel.handle_update(raw)

    assert first == "Salam."
    assert second is None
    assert len(fake.calls) == 1


@pytest.mark.integration
async def test_verify_then_logout_toggles_the_session(seeded: Database) -> None:
    wiring = _wiring(seeded)
    customer = SqlCustomerRepository(seeded).get("C001")
    assert customer is not None
    with seeded.connect() as connection:
        row = connection.execute(
            "SELECT id FROM orders WHERE customer_id = ? ORDER BY id LIMIT 1", (customer.id,)
        ).fetchone()
    assert row is not None
    order_id = str(row["id"])

    verified = await wiring.channel.handle_update(
        _update(10, f"/verify {customer.phone} {order_id}")
    )
    session_hash = hash_channel_id(str(USER), SECRET)
    session = wiring.session_repo.get(session_hash)
    assert verified == VERIFY_OK
    assert session is not None and session.customer_id == customer.id

    logged_out = await wiring.channel.handle_update(_update(11, "/logout"))
    session = wiring.session_repo.get(session_hash)
    assert logged_out == LOGGED_OUT
    assert session is not None and session.customer_id is None


@pytest.mark.integration
async def test_repeated_failed_verifications_lock_the_session(seeded: Database) -> None:
    wiring = _wiring(seeded)

    for update_id in (20, 21, 22):
        reply = await wiring.channel.handle_update(_update(update_id, "/verify 0000000000 X999"))
        assert reply == VERIFY_FAILED

    locked = await wiring.channel.handle_update(_update(23, "/verify 0000000000 X999"))
    assert locked == VERIFY_LOCKED


@pytest.mark.integration
async def test_verify_needs_two_arguments(seeded: Database) -> None:
    wiring = _wiring(seeded)

    assert await wiring.channel.handle_update(_update(30, "/verify 0555")) == VERIFY_USAGE


@pytest.mark.integration
async def test_start_and_help_reply_without_calling_the_agent(seeded: Database) -> None:
    fake = FakeLLM([text_response("never sent")])
    wiring = _Wiring(seeded, MutableClock(FIXED_NOW), fake)

    assert await wiring.channel.handle_update(_update(31, "/start")) == WELCOME
    assert await wiring.channel.handle_update(_update(32, "/help@darijadesk_bot")) == HELP
    assert fake.calls == []
