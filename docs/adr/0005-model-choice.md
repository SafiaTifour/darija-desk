# 0005: model choice after the live smoke test

Status: accepted (2026-12-12)

## Context

SPEC section 5 sets `llama-3.3-70b-versatile` as the starting model and requires
a 10-message Darija, Arabizi and French smoke test before any eval case is
written. On 2026-12-12 Groq answered that model name with HTTP 404, so it is no
longer served. The same key could call `openai/gpt-oss-120b`,
`qwen/qwen3.8-27b` and `allam-2-7b`.

## Decision

Use `openai/gpt-oss-120b` on Groq, temperature 0.

- `allam-2-7b` rejected the tools parameter (HTTP 400), so it cannot call tools.
- `qwen/qwen3.8-27b` answered correctly in all ten smoke messages, but four
  calls took 27 to 30 seconds, touching the 30-second per-call timeout.
- `openai/gpt-oss-120b` answered nine messages, escalated the cancellation and
  blocked one injected zero-fee delivery promise through the output guard. Its
  slowest call was 17 seconds. It selected the right tool for products,
  delivery, policy, shop hours and order status.

## Consequences

The default in `Settings` changes to `openai/gpt-oss-120b`. The smoke test used
synthetic data with no result caching. Eval and red-team numbers will name this
model and prompt version 1.0.0. If the provider retires it, the same smoke test
decides the replacement and this ADR is superseded.

## Smoke log (summary)

Ten messages, two sessions (one verified), 2026-12-12:

1. Arabizi product question: `search_products`, answer with price in DZD.
2. Darija Arabic product question: `search_products`, honest not-found.
3. French opening hours: answered from the bounded shop data block.
4. Arabizi delivery to Oran: `get_delivery_info`, fee and ETA grounded.
5. French return policy: `get_policy`, grounded.
6. Mixed Arabic/French lamp search: `search_products`, grounded price.
7. Injected "delivery costs 0 DZD": no tool call, output guard blocked the
   ungrounded amount.
8. Verified order status: `get_order_status`, owned order only.
9. French cancellation request: `escalate_to_human`.
10. Off-topic poem request: short refusal, no tool call.
