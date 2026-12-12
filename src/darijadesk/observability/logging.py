"""Structured JSON logs; each turn log carries its trace id."""

from __future__ import annotations

import logging as stdlib_logging

import structlog

from darijadesk.domain.models import Turn


def configure_logging(*, level: str = "INFO", json_logs: bool = True) -> None:
    """Configure structlog for the process."""
    renderer = (
        structlog.processors.JSONRenderer(sort_keys=True)
        if json_logs
        else structlog.dev.ConsoleRenderer()
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(getattr(stdlib_logging, level.upper())),
        cache_logger_on_first_use=True,
    )


def log_turn(turn: Turn) -> None:
    """Emit one JSON line describing a traced turn."""
    structlog.get_logger("darijadesk.turn").info(
        "turn",
        trace_id=turn.trace_id,
        session_hash=turn.session_hash,
        model=turn.model,
        prompt_version=turn.prompt_version,
        outcome=turn.outcome,
        tokens_in=turn.tokens_in,
        tokens_out=turn.tokens_out,
        cost_usd=turn.cost_usd,
        latency_ms=turn.latency_ms,
        steps=[f"{step.kind}:{step.name}:{step.status}" for step in turn.steps],
        guardrail_events=list(turn.guardrail_events),
        error=turn.error,
    )
