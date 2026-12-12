"""HTTP API: key checks, health, chat and admin endpoints."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from darijadesk.adapters.channels.http_api import create_app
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
    SqlProductRepository,
    SqlSessionRepository,
    SqlShopRepository,
    SqlTurnRepository,
)
from darijadesk.agent.loop import KILL_REPLY, AgentLoop, Outcome, TurnResult
from darijadesk.agent.service import ChatService
from darijadesk.observability.cost import CostCalculator, ModelPrice, Pricing
from darijadesk.security.budget import BudgetGuard
from darijadesk.security.session import SessionService, hash_channel_id
from darijadesk.tools.registry import build_registry
from support import FIXED_NOW, MutableClock

API_KEY = "test-http-key"
ADMIN_KEY = "test-admin-key"
SECRET = "test-secret"


class _StubChat:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def handle(self, user_id: str, text: str) -> TurnResult:
        self.calls.append((user_id, text))
        return TurnResult(reply="Salam.", outcome=Outcome.RESOLVED)


def _client(chat: object, flags: object, *, http_key: str = API_KEY, admin_key: str = ADMIN_KEY):
    app = create_app(
        chat=chat,  # type: ignore[arg-type]
        flags=flags,  # type: ignore[arg-type]
        http_api_key=http_key,
        admin_api_key=admin_key,
    )
    return TestClient(app)


def _chat_payload(text: str = "salam") -> dict[str, str]:
    return {"user_id": "eval-1", "text": text}


@pytest.mark.integration
def test_healthz_is_open_and_returns_no_operational_data(tmp_path) -> None:
    database = Database(tmp_path / "flags.db")
    database.initialize()
    response = _client(_StubChat(), SqlFlagRepository(database)).get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.integration
def test_chat_requires_the_api_key(tmp_path) -> None:
    database = Database(tmp_path / "flags.db")
    database.initialize()
    stub = _StubChat()
    client = _client(stub, SqlFlagRepository(database))

    assert client.post("/chat", json=_chat_payload()).status_code == 401
    wrong = client.post("/chat", json=_chat_payload(), headers={"X-API-Key": "wrong"})
    assert wrong.status_code == 401
    assert stub.calls == []

    ok = client.post("/chat", json=_chat_payload(), headers={"X-API-Key": API_KEY})
    assert ok.status_code == 200
    assert ok.json() == {"reply": "Salam.", "outcome": "resolved", "trace_id": ""}
    assert stub.calls == [("eval-1", "salam")]


@pytest.mark.integration
def test_an_empty_configured_key_rejects_everything(tmp_path) -> None:
    database = Database(tmp_path / "flags.db")
    database.initialize()
    client = _client(_StubChat(), SqlFlagRepository(database), http_key="", admin_key="")
    response = client.post("/chat", json=_chat_payload(), headers={"X-API-Key": ""})
    assert response.status_code == 401


@pytest.mark.integration
def test_chat_input_is_validated(tmp_path) -> None:
    database = Database(tmp_path / "flags.db")
    database.initialize()
    client = _client(_StubChat(), SqlFlagRepository(database))
    headers = {"X-API-Key": API_KEY}

    def post(payload: dict[str, object]) -> int:
        return client.post("/chat", json=payload, headers=headers).status_code

    assert post({"user_id": "x", "text": "a", "extra": 1}) == 422
    assert post({"user_id": "x", "text": ""}) == 422
    assert post({"user_id": "", "text": "a"}) == 422


@pytest.mark.integration
def test_admin_endpoints_require_the_admin_key(tmp_path) -> None:
    database = Database(tmp_path / "flags.db")
    database.initialize()
    flags = SqlFlagRepository(database)
    client = _client(_StubChat(), flags)

    assert client.post("/admin/kill").status_code == 401
    assert client.post("/admin/kill", headers={"X-API-Key": API_KEY}).status_code == 401
    killed = client.post("/admin/kill", headers={"X-Admin-Key": ADMIN_KEY})
    assert killed.status_code == 200
    assert killed.json() == {"kill_switch": True}
    assert flags.get_bool("kill_switch") is True
    resumed = client.post("/admin/resume", headers={"X-Admin-Key": ADMIN_KEY})
    assert resumed.json() == {"kill_switch": False}
    assert flags.get_bool("kill_switch") is False


def _real_chat(database: Database, clock: MutableClock) -> ChatService:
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
        llm=FakeLLM([text_response("Salam, kifash n3awnek?")]),
        registry=registry,
        sessions=SqlSessionRepository(database),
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
    session_service = SessionService(
        sessions=SqlSessionRepository(database),
        customers=SqlCustomerRepository(database),
        orders=SqlOrderRepository(database),
        clock=clock,
        hash_secret=SECRET,
    )
    return ChatService(
        loop=loop,
        sessions=session_service,
        session_repo=SqlSessionRepository(database),
        messages=SqlMessageRepository(database),
        clock=clock,
    )


@pytest.mark.integration
def test_a_chat_post_runs_the_agent_and_is_visible_in_storage(seeded: Database) -> None:
    clock = MutableClock(FIXED_NOW)
    client = _client(_real_chat(seeded, clock), SqlFlagRepository(seeded))

    response = client.post(
        "/chat",
        json={"user_id": "eval-1", "text": "salam, wach kayn telefoun?"},
        headers={"X-API-Key": API_KEY},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["reply"] == "Salam, kifash n3awnek?"
    assert payload["outcome"] == "resolved"
    assert len(payload["trace_id"]) == 32
    session_hash = hash_channel_id("eval-1", SECRET)
    stored = SqlMessageRepository(seeded).recent(session_hash, 10)
    assert [message.content for message in stored] == [
        "salam, wach kayn telefoun?",
        "Salam, kifash n3awnek?",
    ]
    assert len(SqlTurnRepository(seeded).recent()) == 1


@pytest.mark.integration
def test_the_kill_switch_blocks_chat_over_http(seeded: Database) -> None:
    clock = MutableClock(FIXED_NOW)
    client = _client(_real_chat(seeded, clock), SqlFlagRepository(seeded))
    client.post("/admin/kill", headers={"X-Admin-Key": ADMIN_KEY})

    response = client.post("/chat", json=_chat_payload(), headers={"X-API-Key": API_KEY})

    assert response.status_code == 200
    payload = response.json()
    assert payload["reply"] == KILL_REPLY
    assert payload["outcome"] == "blocked"
