# ADR 0011: session-bound authorization in the tools

- Status: accepted
- Date: 2026-12-12

## Context

The model decides which tools to call and with which arguments. A prompt rule
("only look up orders for the verified customer") is a suggestion to a component
that an attacker may control through injected text. Order data is the most
sensitive asset the agent can read, so an incorrect lookup is a real data leak,
not a support mistake.

## Decision

Authorization is enforced below the model, in the tool and its data access:

- The session carries the verified `customer_id` (HMAC hashed) set only by the
  phone plus order-id verification flow.
- `get_order_status` is not offered to an unverified session: the registry hides
  it from the schema list and rejects the name again at execution, so a stale or
  injected call cannot run.
- The order repository queries by both customer and order id, so even a valid
  call cannot read another customer's order.

## Consequences

- Prompt injection can at worst produce a refused or generic reply; it cannot
  widen the data the session may read.
- The registry takes the session on every call; tools never read global state.
- Covered by the compromised-model tests in `tests/security/` and the
  authorization red-team categories (`idor_enumeration`, `unverified_access`).
