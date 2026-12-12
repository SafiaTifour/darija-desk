"""Chat service: session, daily counting, per-user lock and redacted history."""

from __future__ import annotations

import asyncio

import pytest

from darijadesk.adapters.llm.fake import FakeLLM, text_response, tool_call_response
from darijadesk.adapters.storage.db import Database
from darijadesk.adapters.storage.repositories import (
    SqlCustomerRepository,
    SqlDeliveryRepository,
    SqlFaqRepository,
    SqlFlagRepository,
    SqlHandoffRepository,
    SqlMessageRepository,
    SqlOrderRepository,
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
USER = "tg-user"
COST = CostCalculator(
    Pricing(default=ModelPrice(input_usd_per_million=1.0, output_usd_per_million=2.0))
)


class _Wiring:
    def __init__(self, database: Database, llm: FakeLLM, clock: MutableClock) -> None:
        self.clock = clock
        self.messages = SqlMessageRepository(database)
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
            messages=self.messages,
            handoffs=SqlHandoffRepository(database),
            flags=SqlFlagRepository(database),
            shop=SqlShopRepository(database),
            clock=clock,
            budget=BudgetGuard(clock),
            turns=SqlTurnRepository(database),
            cost=COST,
            model="test-model",
            canary_factory=lambda: "cnr-test",
        )
        self.service = ChatService(
            loop=loop,
            sessions=self.session_service,
            session_repo=self.session_repo,
            messages=self.messages,
            clock=clock,
        )

    @property
    def session_hash(self) -> str:
        return hash_channel_id(USER, SECRET)


def _wiring(seeded: Database, responses: list[object]) -> _Wiring:
    return _Wiring(seeded, FakeLLM(responses), MutableClock(FIXED_NOW))  # type: ignore[arg-type]


@pytest.mark.integration
async def test_a_turn_is_stored_redacted_and_counted(seeded: Database) -> None:
    wiring = _wiring(seeded, [text_response("Salam, kifash n3awnek?")])
    result = await wiring.service.handle(USER, "salam, n3ayet 0559999999")

    assert result.outcome.value == "resolved"
    stored = wiring.messages.recent(wiring.session_hash, 10)
    assert [message.content for message in stored] == [
        "salam, n3ayet [phone]",
        "Salam, kifash n3awnek?",
    ]
    session = wiring.session_repo.get(wiring.session_hash)
    assert session is not None
    assert session.messages_today == 1
    assert session.messages_date == FIXED_NOW.date()


@pytest.mark.integration
async def test_history_is_replayed_to_the_model(seeded: Database) -> None:
    inner = FakeLLM([text_response("Salam."), text_response("Oui, toujours disponible.")])
    wiring = _Wiring(seeded, inner, MutableClock(FIXED_NOW))
    await wiring.service.handle(USER, "salam")
    await wiring.service.handle(USER, "wach mazal kayn?")

    replay = [message.content for message in inner.calls[1][-3:]]
    assert replay == ["salam", "Salam.", "wach mazal kayn?"]
    session = wiring.session_repo.get(wiring.session_hash)
    assert session is not None and session.messages_today == 2


@pytest.mark.integration
async def test_the_daily_counter_resets_on_a_new_day(seeded: Database) -> None:
    wiring = _wiring(seeded, [text_response("Salam."), text_response("Salam.")])
    await wiring.service.handle(USER, "salam")
    wiring.clock.advance(days=1)
    await wiring.service.handle(USER, "salam")

    session = wiring.session_repo.get(wiring.session_hash)
    assert session is not None
    assert session.messages_today == 1
    assert session.messages_date == wiring.clock.now().date()


@pytest.mark.integration
async def test_a_verified_session_reaches_the_order_tool(seeded: Database) -> None:
    customer = SqlCustomerRepository(seeded).get("C001")
    assert customer is not None
    with seeded.connect() as connection:
        row = connection.execute(
            "SELECT id FROM orders WHERE customer_id = ? ORDER BY id LIMIT 1", (customer.id,)
        ).fetchone()
    assert row is not None
    order_id = str(row["id"])

    inner = FakeLLM(
        [
            tool_call_response("get_order_status", f'{{"order_id": "{order_id}"}}'),
            text_response("Votre commande est en cours de préparation."),
        ]
    )
    wiring = _Wiring(seeded, inner, MutableClock(FIXED_NOW))
    wiring.session_service.verify(USER, customer.phone, order_id)

    result = await wiring.service.handle(USER, f"bghit n3ref commande {order_id}")

    assert result.tools_called == ("get_order_status",)
    tool_names = [tool["function"]["name"] for tool in inner.tool_schemas[0]]  # type: ignore[index]
    assert "get_order_status" in tool_names


@pytest.mark.integration
async def test_two_concurrent_messages_from_one_user_are_serialized(seeded: Database) -> None:
    class _SlowFake(FakeLLM):
        active = 0
        peak = 0

        async def complete(self, *args: object, **kwargs: object):  # type: ignore[override]
            _SlowFake.active += 1
            _SlowFake.peak = max(_SlowFake.peak, _SlowFake.active)
            await asyncio.sleep(0.05)
            try:
                return await super().complete(*args, **kwargs)  # type: ignore[arg-type]
            finally:
                _SlowFake.active -= 1

    inner = _SlowFake([text_response("Un."), text_response("Deux.")])
    wiring = _Wiring(seeded, inner, MutableClock(FIXED_NOW))
    await asyncio.gather(
        wiring.service.handle(USER, "premier"),
        wiring.service.handle(USER, "deuxieme"),
    )

    assert _SlowFake.peak == 1
    stored = wiring.messages.recent(wiring.session_hash, 10)
    assert [message.content for message in stored] == ["premier", "Un.", "deuxieme", "Deux."]
