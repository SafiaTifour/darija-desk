# ADR 0010: own trace store instead of an external observability platform

- Status: accepted
- Date: 2026-12-12

## Context

Langfuse, Phoenix and OpenTelemetry backends give dashboards and search out of
the box, but they add a service, credentials and a network dependency to a
single-shop deployment. The project also needs the traces in CI, where no
external service is reachable, and on a machine that may only run a container
and a SQLite file. SPEC section 2 lists OpenTelemetry export as out of scope.

## Decision

Turns are persisted in the same SQLite database as sessions and handoffs
(`turns` table, `observability/tracing.py`, `SqlTurnRepository`). Each row keeps
the trace id, prompt and pack hashes, model, outcome, tokens, shadow cost,
latency, redacted step arguments and guardrail events. The Streamlit dashboard
reads that table through a read-only connection. Structured JSON logs carry the
trace id so a log line can be joined to a row.

## Consequences

- The evals, the dashboard, `make report` and the resilience tests all read one
  source of truth, with no exporter to configure.
- Retention is a `purge --days N` command over local rows, and backup is copying
  one file.
- The cost is scale: SQLite fits one shop, not multi-tenant fleets. An
  OpenTelemetry exporter can be added later as a roadmap item without changing
  the trace model.
