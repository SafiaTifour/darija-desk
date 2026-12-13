# Runbook

## First run

```bash
git clone https://github.com/SafiaTifour/darija-desk && cd darija-desk
cp .env.example .env
# set LLM_BASE_URL, LLM_MODEL and LLM_API_KEY; generate the secret:
openssl rand -hex 32        # paste into SESSION_HASH_SECRET
make install seed run
```

`make run` serves `POST /chat` on `127.0.0.1:8000`; `/healthz` is public and the
chat and admin endpoints need `X-API-Key` and `X-Admin-Key`. `make dashboard`
opens the read-only traces view; `make bot` needs `TELEGRAM_BOT_TOKEN`.

With Docker:

```bash
cp .env.example .env    # same edits, plus TELEGRAM_BOT_TOKEN for the bot
docker compose up -d --build
```

Compose seeds the shared volume, then starts the API (`127.0.0.1:8000`), the
dashboard (`127.0.0.1:8501`) and the bot. The `seed` container exits 0 by design.
`docker compose ps` should show `api` and `dashboard` as `healthy`.

## Configuration

| Variable | Purpose |
| --- | --- |
| `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | OpenAI-compatible provider; the default is OpenRouter with `openai/gpt-oss-120b` (ADR 0008). |
| `LLM_FALLBACK_MODEL` | optional second model for provider failures. |
| `LLM_CACHE_MODE` | `live`, `record` or `replay`; `replay` is for CI only. |
| `TELEGRAM_BOT_TOKEN` | BotFather token; leave empty to run without the bot. |
| `HTTP_API_KEY`, `ADMIN_API_KEY` | shared keys for `/chat` and `/admin/*`; empty values reject every request. |
| `SESSION_HASH_SECRET` | HMAC key for session hashes; changing it invalidates all sessions. |
| `DAILY_BUDGET_USD`, `CONVERSATION_TOKEN_BUDGET` | spend and context caps. |
| `RETENTION_DAYS` | default cutoff for `purge`. |

Secrets live in `.env` only. `.env` is git-ignored, gitleaks runs in pre-commit
and CI, and no command in this repository prints environment values.

## Everyday operations

- **Health**: `curl -s 127.0.0.1:8000/healthz`; the container healthcheck runs
  the same call.
- **Dashboard**: KPIs, turn explorer (with steps), handoff queue, guardrail
  events and daily spend. It opens SQLite in read-only mode and never reads the
  messages table.
- **Traces**: each turn logs one JSON line with `trace_id`; the dashboard links
  the same id. Prompt version, pack hash, model, tokens, cost, latency and
  guardrail events are on the row.
- **Handoffs**: open rows in `handoffs` (visible in the dashboard). Customers
  cannot see them; a human answers out of band (owner replies are roadmap).
- **Retention**: `darijadesk purge --days 30` deletes old messages, turns,
  handoffs, sessions and processed updates. Run it from cron after a backup.
- **Backup**: stop the bot and API, then
  `sqlite3 data/darijadesk.db ".backup 'darijadesk-$(date +%F).db'"`.
  For compose, `docker compose stop api bot` first and copy the volume file.

## Incident response

1. **Stop the agent**: `darijadesk kill`, or
   `curl -X POST -H "X-Admin-Key: $ADMIN_API_KEY" 127.0.0.1:8000/admin/kill`.
   The kill switch blocks before the model is called; `resume` clears it.
2. **Inspect**: find the turn in the dashboard by time or trace id; check
   `outcome` and `guardrail_events` (`injection:*`, `ungrounded:*`, `canary`,
   `pii:*`).
3. **Contain**: rotate `LLM_API_KEY`, `TELEGRAM_BOT_TOKEN` (BotFather `/revoke`),
   `HTTP_API_KEY` and `ADMIN_API_KEY`; restart. Rotating
   `SESSION_HASH_SECRET` invalidates every verified session.
4. **Preserve evidence**: do not purge or edit trace rows before the incident is
   understood.
5. **Recover**: resume only after the failed turn is explained. If the failure
   came from a prompt, tool or guard change, fix it test-first and re-record the
   replay cache in the same pull request.

## Failure playbook

| Symptom | Check | Action |
| --- | --- | --- |
| `/chat` returns 503 | provider status, `LLM_API_KEY`, breaker state | keys rotate, provider recovers, breaker probes again after the cooldown |
| Empty or generic reply | trace `outcome` and `error` | a blocked turn returns one of the fixed fallbacks; inspect the trace id |
| Verification fails | phone and order id belong to one customer? three failures lock for 15 minutes | wait, or `/logout` then retry with the seeded demo pair |
| Daily budget reached | `turns` spend for the UTC day | raise `DAILY_BUDGET_USD` deliberately or resume next day |
| Dashboard shows an old window | sidebar window | pick "All time"; data is bucketed by the turn timestamp |
| `evals-replay` fails on a cache miss | changed prompt, tools or model | re-record with `darijadesk eval --mode record` and commit the cache diff |
| Database locked | a long write or a stale process | SQLite retries once; stop duplicate writers, never delete the WAL file |

## Demo verification

The seed data is deterministic. A verified demo session is customer `C001`,
phone `0550123401`, order `ORD-0023` (delivered, tracking `YAL-174299`). In
Telegram run `/verify`, then ask `Commande ORD-0023, wach waslat?`.
