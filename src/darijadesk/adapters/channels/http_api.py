"""FastAPI surface: chat for evals and tests, health and admin actions."""

from __future__ import annotations

import hmac
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from darijadesk.agent.service import ChatService
from darijadesk.domain.errors import DarijaDeskError
from darijadesk.domain.ports import FlagRepository

MAX_USER_ID = 64
MAX_TEXT = 4000


class ChatRequest(BaseModel):
    """One inbound message bound to a channel user."""

    model_config = ConfigDict(extra="forbid")

    user_id: str = Field(min_length=1, max_length=MAX_USER_ID)
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class ChatResponse(BaseModel):
    """The reply plus the turn outcome and its trace id."""

    reply: str
    outcome: str
    trace_id: str = ""


class KillResponse(BaseModel):
    """Current state of the kill switch."""

    kill_switch: bool


def create_app(
    *,
    chat: ChatService,
    flags: FlagRepository,
    http_api_key: str,
    admin_api_key: str,
) -> FastAPI:
    """Build the API app; empty configured keys reject every request."""
    app = FastAPI(
        title="DarijaDesk",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    def api_key(x_api_key: Annotated[str | None, Header()] = None) -> None:
        _require(x_api_key, http_api_key)

    def admin_key(x_admin_key: Annotated[str | None, Header()] = None) -> None:
        _require(x_admin_key, admin_api_key)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/chat", response_model=ChatResponse, dependencies=[Depends(api_key)])
    async def chat_endpoint(body: ChatRequest) -> ChatResponse:
        try:
            result = await chat.handle(body.user_id, body.text)
        except DarijaDeskError as exc:
            raise HTTPException(status_code=503, detail="service unavailable") from exc
        return ChatResponse(
            reply=result.reply, outcome=result.outcome.value, trace_id=result.trace_id
        )

    @app.post("/admin/kill", response_model=KillResponse, dependencies=[Depends(admin_key)])
    def kill() -> KillResponse:
        flags.set_bool("kill_switch", True)
        return KillResponse(kill_switch=True)

    @app.post("/admin/resume", response_model=KillResponse, dependencies=[Depends(admin_key)])
    def resume() -> KillResponse:
        flags.set_bool("kill_switch", False)
        return KillResponse(kill_switch=False)

    return app


def _require(provided: str | None, expected: str) -> None:
    if (
        not expected
        or provided is None
        or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))
    ):
        raise HTTPException(status_code=401, detail="unauthorized")
