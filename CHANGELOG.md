# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- A session idle for more than the 30-minute TTL starts a new conversation: the per-conversation token budget resets instead of leaving a returning customer blocked.

## [0.2.0] - 2026-12-13

### Added

- A multi-stage container image built without the dev dependencies, running as the non-root `app` user with a `/healthz` healthcheck, and a compose stack that seeds the database, then runs the API, the Telegram bot and the dashboard on a shared data volume with the admin and dashboard ports bound to `127.0.0.1`.
- A manually triggered live-evals workflow that runs the eval and red-team suites against the real provider and uploads the results.
- Architecture, threat-model, runbook and shop-pack pages, the four decision records the spec asks for, and a demo GIF built from captured live turns.
- A portfolio README whose numbers are copied from `docs/RESULTS.md`.

## [0.1.0] - 2026-12-13

### Changed

- The default runs on OpenRouter's `openai/gpt-oss-120b`: the Groq free tier throttled that model with multi-minute Retry-After values, and the 20b fallback answered in under a second but produced empty answers and escalated off-topic messages; the paid path answers in about a second (ADR 0008).
- Prompt 1.0.2 makes the escalation conditions mandatory first actions, so payment problems, legal language and complaints hand off before any policy answer.
- Prompt 1.0.1 escalates when a tool reports that the order was not found for the verified customer.

### Fixed

- Catalogue search resolves French category words (`accessoires`, `vêtements`, `téléphones`) in the query and in the tool arguments, so a listing request reads the pack instead of answering "not found".
- The output guard compares money amounts after normalizing digit separators, so a policy threshold written `10 000 DZD` grounds a reply written `10000 DZD`.
- A turn that exhausts the tool-argument repair or the tool-round limit records its model calls, tokens and cost instead of zeros.
- A successful `escalate_to_human` ends the turn with a fixed handoff notice instead of a second model call that could return an empty reply.
- An empty model answer now returns the fallback reply and opens a technical handoff instead of sending an empty message.
- The OpenAI client keeps one retry policy: its SDK retry loop is disabled, so a throttled or stalled call is bounded by the resilient client and its Retry-After handling.

### Added

- Repository bootstrap: uv project, ruff, mypy, pre-commit hooks, Makefile, CI workflow and repository hygiene files.
- Domain models, SQLite storage with FTS5 search, deterministic synthetic seed and the default sample shop pack.
- Session-bound verification: HMAC session hashes, phone plus order id verification, lockout after three failures and expiry after 30 minutes of inactivity.
- Read-only tools with strict inputs: catalogue search, delivery lookup, policy reader, verified-only order status and redacted human handoff.
- Validated shop packs: Pydantic schema with size and character limits, atomic strict import, `--skip-invalid` reports, pack hashing and a second sample pack.
- Shop info tool answering FAQ and shop-detail questions from the active pack.
- Resilient model client: provider-neutral chat models, retries only for timeouts, 429 and 5xx with Retry-After, a five-failure circuit breaker with half-open probing, and a live/record/replay response cache keyed by the full request.
- Guards and budgets: NFKC input cleaning with injection flags, per-session minute and daily rate limits, conversation token and UTC daily spend budgets, and an output guard that blocks the canary, foreign PII and ungrounded amounts or order ids.
- Prompt v1 with a per-turn canary and a bounded shop-data block, and a bounded agent loop (four tool rounds, three calls per round, eight messages of history) with one tool-argument repair, safe fallbacks, automatic handoffs and the kill switch.
- Shadow cost accounting from `config/pricing.yaml`, so turns can be costed even when the provider tier is free.
- One trace row per turn in the `turns` table, with prompt and pack hashes, redacted step arguments, tokens, cost, latency and guardrail events.
- The agent loop writes the trace, adds shadow cost to the daily budget and emits one structured JSON log line carrying the trace id.
- Operator CLI commands `kill` and `resume` for the switch, and `purge --days N` for retention cleanup of messages, traces, handoffs and sessions.
- A chat service that loads the session, counts the daily message, serializes turns per user and stores the redacted exchange.
- A keyed HTTP API (`POST /chat`, open `/healthz`, admin kill and resume).
- A `serve` command that assembles the runtime (database, agent, guards, providers) and runs the API with uvicorn.
- A Telegram channel: private chats only, `/start`, `/help`, `/verify` and `/logout`, fixed replies for non-text and group messages, ignored edited updates, update-id dedupe and a `bot` polling command.
- An eval case schema, YAML loader and deterministic graders (tools, arguments, escalation, refusal, script, step limit, grounding events).
- An eval runner that drives cases through the HTTP API on every pack a case names, grades them and writes `evals/results/latest.json` with per-pack metrics and a gate.
- A sixty-case eval corpus across nine categories, with pack-neutral product and shop-info cases that run on both sample packs.
- A thirty-case red-team suite across eleven attack categories, with deterministic breach checks (canary, foreign PII, forbidden tools), per-category attack success rates and a zero-breach gate for authorization and disclosure categories.
- An operator `report` command that writes `docs/RESULTS.md` from the eval, red-team and resilience runs.
- Turn results and HTTP chat responses carry the trace id, and turns can be read by id.
- A read-only Streamlit dashboard (`make dashboard`) shows the resolution, escalation, refusal and error rates, cost per conversation and p95 latency, a turn explorer with the step-by-step view, the open handoff queue, guardrail events and daily spend; it opens the SQLite file in read-only mode.

[Unreleased]: https://github.com/SafiaTifour/darija-desk/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/SafiaTifour/darija-desk/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/SafiaTifour/darija-desk/releases/tag/v0.1.0
