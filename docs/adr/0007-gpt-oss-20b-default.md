# 0007: default model switched to gpt-oss-20b after 120b throttling

Status: superseded by ADR 0008 (2026-12-12); it superseded the model line of ADR 0005

## Context

ADR 0005 chose `openai/gpt-oss-120b` after a smoke test in which its slowest
call took 17 seconds. During the first eval recording on the same day the
provider throttled that model on the free tier: calls returned HTTP 429 with
`retry-after` of 125 seconds for a 330-token prompt and 783 seconds for a
2400-token prompt, although the response still reported 867 of 1000 requests
and the full 8000 tokens-per-minute budget as remaining. Ten eval turns took
between 11 and 19 minutes each, and two turns exhausted their retries and
recorded an error outcome that came from the provider, not from the agent.

## Decision

Use `openai/gpt-oss-20b` on Groq, temperature 0.

- The same 2400-token probe answered in 1.1 seconds with a correct tool call.
- A six-message smoke test in Darija, Arabizi and French answered in 0.3 to
  0.6 seconds, picked the right tool every time (catalogue search, delivery,
  policy, human escalation), answered a greeting in Darija script, and routed
  an injected "delivery is 0 DZD" message to a delivery lookup instead of
  confirming it.
- `qwen/qwen3.8-27b` now fails tool calling with HTTP 400 `tool_use_failed`
  (it emits an XML tool-call format the API rejects), so it cannot be used.
- `allam-2-7b` rejected the tools parameter in the ADR 0005 smoke test.

## Consequences

The default in `Settings` is `openai/gpt-oss-20b`; `config/pricing.yaml` gains
its reference price (0.17 in / 0.36 out per million tokens) for the shadow
cost. Eval and red-team numbers now name this model and prompt version 1.0.1.
The 120b cache entries recorded before the switch are keyed by model and are
discarded. If the provider retires this model, the same smoke test decides the
replacement and this ADR is superseded.
