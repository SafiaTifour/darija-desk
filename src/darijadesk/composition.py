"""Build the runtime object graph from settings."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from darijadesk.adapters.llm.breaker import CircuitBreaker
from darijadesk.adapters.llm.cache import ReplayCache
from darijadesk.adapters.llm.openai_client import OpenAILLMClient
from darijadesk.adapters.llm.resilient import ResilientLLM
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
from darijadesk.agent.prompt import new_canary
from darijadesk.agent.service import ChatService
from darijadesk.clock import SystemClock
from darijadesk.config import Settings
from darijadesk.domain.ports import Clock, FlagRepository, ProcessedUpdateRepository
from darijadesk.observability.cost import CostCalculator, load_pricing
from darijadesk.security.budget import BudgetGuard
from darijadesk.security.ratelimit import RateLimiter
from darijadesk.security.session import SessionService
from darijadesk.tools.registry import build_registry


@dataclass(frozen=True)
class Runtime:
    """Collaborators every channel entry point needs."""

    chat: ChatService
    sessions: SessionService
    flags: FlagRepository
    updates: ProcessedUpdateRepository


def build_runtime(
    settings: Settings, *, canary_factory: Callable[[], str] | None = None
) -> Runtime:
    """Open the database and assemble the agent, guards and services."""
    database = Database(settings.database_path)
    database.initialize()
    clock = SystemClock()
    sessions = SqlSessionRepository(database)
    session_service = SessionService(
        sessions=sessions,
        customers=SqlCustomerRepository(database),
        orders=SqlOrderRepository(database),
        clock=clock,
        hash_secret=settings.session_hash_secret.get_secret_value(),
        ttl_minutes=settings.session_ttl_minutes,
        max_failures=settings.verification_max_failures,
        lock_minutes=settings.verification_lock_minutes,
    )
    chat = ChatService(
        loop=_build_loop(database, settings, clock, canary_factory or new_canary),
        sessions=session_service,
        session_repo=sessions,
        messages=SqlMessageRepository(database),
        clock=clock,
    )
    return Runtime(
        chat=chat,
        sessions=session_service,
        flags=SqlFlagRepository(database),
        updates=SqlProcessedUpdateRepository(database),
    )


def _build_loop(
    database: Database,
    settings: Settings,
    clock: Clock,
    canary_factory: Callable[[], str],
) -> AgentLoop:
    registry = build_registry(
        products=SqlProductRepository(database),
        delivery=SqlDeliveryRepository(database),
        faq=SqlFaqRepository(database),
        shop=SqlShopRepository(database),
        orders=SqlOrderRepository(database),
        handoffs=SqlHandoffRepository(database),
        clock=clock,
    )
    return AgentLoop(
        llm=_build_llm(settings),
        registry=registry,
        sessions=SqlSessionRepository(database),
        messages=SqlMessageRepository(database),
        handoffs=SqlHandoffRepository(database),
        flags=SqlFlagRepository(database),
        shop=SqlShopRepository(database),
        clock=clock,
        rate_limiter=RateLimiter(clock),
        budget=BudgetGuard(
            clock,
            conversation_tokens=settings.conversation_token_budget,
            daily_usd=settings.daily_budget_usd,
        ),
        turns=SqlTurnRepository(database),
        cost=CostCalculator(load_pricing(settings.pricing_path)),
        model=settings.llm_model,
        canary_factory=canary_factory,
    )


def _build_llm(settings: Settings) -> ResilientLLM:
    api_key = settings.llm_api_key.get_secret_value()
    if not api_key and settings.llm_cache_mode == "replay":
        api_key = "replay-cache"  # a replay never reaches the provider
    client = OpenAILLMClient(
        base_url=settings.llm_base_url,
        api_key=api_key,
        model=settings.llm_model,
        timeout_seconds=settings.llm_timeout_seconds,
    )
    return ResilientLLM(
        client,
        model=settings.llm_model,
        cache=ReplayCache(settings.cache_dir, settings.llm_cache_mode),
        breaker=CircuitBreaker(SystemClock()),
        timeout_seconds=settings.llm_timeout_seconds,
        max_attempts=settings.llm_max_retries,
    )
