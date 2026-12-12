# Architecture

The system is one Python process per entry point (HTTP API, Telegram bot,
dashboard) sharing a SQLite database and the same `ChatService`.

## Layers

```
domain/          models, ports (Protocols), errors, text normalization
security/        input and output guards, sessions, rate limits, budgets, redaction
tools/           six tools with strict Pydantic inputs, registry and safe errors
agent/           prompt assembly, agent loop, grounding, chat service
adapters/
  storage/       SQLite schema, repositories, seed
  llm/           OpenAI client, resilient wrapper, breaker, replay cache
  channels/      FastAPI app, Telegram channel
observability/   tracing, shadow cost, structured logging, dashboard snapshot
shop_pack/       pack schema, validated importer, synonym table
composition.py   builds the object graph from Settings
cli.py           seed, import-shop, serve, bot, kill, resume, purge, eval, redteam, report
dashboard/       Streamlit page, read-only
```

The architecture test enforces two rules: `domain/` imports no other project
package, and `agent/` exports no concrete adapter. Dependencies are passed
through constructors; there is no global mutable state.

## Turn lifecycle

```mermaid
sequenceDiagram
    participant C as Channel (API, Telegram)
    participant S as ChatService
    participant G as Guards
    participant L as AgentLoop
    participant T as Tools
    participant M as LLM
    participant D as SQLite

    C->>S: user id + text
    S->>S: HMAC session hash, per-session lock
    S->>G: input cleaning, injection flags, rate limit
    S->>D: count daily message, load history
    S->>L: run one turn
    loop bounded tool rounds
        L->>G: token and spend budget check
        L->>M: chat completion (history, tool schemas)
        M-->>L: text or tool calls
        L->>T: validated calls, session passed explicitly
        T-->>L: bounded result or generic failure
    end
    L->>G: output canary, PII and grounding check
    L->>D: trace row, shadow cost, guardrail events
    S->>D: redacted user and assistant messages
    S-->>C: reply, outcome, trace id
```

The loop stops on an answer, a model-driven escalation, the step limit, an
exhausted repair budget or a blocked budget. Every stop writes a trace row.

## Data

One SQLite file (WAL mode) holds sessions, messages, customers, orders,
products and FTS index, synonyms, FAQ, handoffs, flags, processed updates and
turns. All customer-facing text is synthetic. Traces store redacted step
arguments; the dashboard never opens the messages table.

## Channels

- HTTP: `POST /chat` (keyed), `/healthz`, `/admin/kill`, `/admin/resume` (admin
  key). Used by evals and tests.
- Telegram: polling, private chats only, `/start`, `/help`, `/verify`,
  `/logout`; update-id dedupe.
- Dashboard: Streamlit, read-only over the traces database; bound to localhost
  in compose.

## Model path

`ResilientLLM` wraps `OpenAILLMClient` with one retry policy (timeouts, 429 and
5xx, honouring `Retry-After`), a five-failure circuit breaker with half-open
probing, and the replay cache (ADR 0012). Shadow cost comes from
`config/pricing.yaml`, so a free provider tier is still costed.

## CI

`ci.yml` runs four required jobs: `lint-type`, `tests`, `security` (bandit,
pip-audit, gitleaks) and `evals-replay` (eval and red-team suites over the
committed cache). Actions are pinned by commit SHA, permissions default to
`contents: read`, and concurrency cancels superseded runs. `live-evals.yml` is a
manual dispatch for live provider checks.
