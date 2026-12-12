# 0008: OpenRouter serves gpt-oss-120b for the recorded baseline

Status: accepted (2026-12-12), supersedes ADR 0007

## Context

ADR 0005 chose `openai/gpt-oss-120b`, but the Groq free tier then throttled
that model with Retry-After values of 125 to 783 seconds, so ADR 0007 moved
the default to `openai/gpt-oss-20b`. That model recorded the corpus at 81 of
82 cases, yet it also produced two empty answers in 93 turns (the loop now
falls back and hands off) and escalated an off-topic football question
instead of refusing it.

The same API key is not the only credential available: an OpenRouter key with
a five-dollar limit answers `openai/gpt-oss-120b` in 1.0 to 1.4 seconds with
correct tool calls for product search, delivery and human escalation.

## Decision

Use OpenRouter (`https://openrouter.ai/api/v1`) with `openai/gpt-oss-120b`,
temperature 0.

- OpenRouter lists it at 0.09 USD per million input tokens and 0.36 per
  million output tokens, so one full recording of the eval corpus (93 calls,
  about 2300 tokens in and 300 out each) and the red-team suite costs roughly
  four cents against the five-dollar limit.
- The tool-call shape matches the OpenAI schema the client already speaks;
  no client change is needed beyond the base URL and model.
- The model that ADR 0005 validated is back, on a paid path with no
  per-minute throttling observed.

## Consequences

`Settings` defaults to the OpenRouter base URL and `openai/gpt-oss-120b`;
`config/pricing.yaml` takes the OpenRouter reference prices. The eval and
red-team replay cache is re-recorded against this model and prompt 1.0.2, and
the report names both. The Groq key remains valid for smoke tests but is no
longer the recorded path. ADR 0007 is superseded on provider and model.
