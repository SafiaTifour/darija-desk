# ADR 0004: tool output limits

- Status: accepted
- Date: 2026-12-12

## Context

SPEC section 6 caps free-text tool fields at 300 characters, but `get_policy`
must return a usable policy excerpt and `get_policy` files may hold up to 8 KB.
Applying 300 characters to the policy body would make the tool useless, while
returning 8 KB on every call enlarges prompts and injection surface.

## Decision

Free-text fields that describe one entity (product names and descriptions,
delivery notes, tracking notes, order item names, handoff summaries) are
cleaned and truncated to 300 characters. The policy body is the single
exception: it is cleaned and truncated to 2000 characters. Policy files are
still validated to at most 8 KB at import time, so the tool never reads an
unbounded file.

## Consequences

- Policies remain usable for answers without letting a poisoned pack dominate
  the context window.
- Tool outputs stay bounded and allowlisted, which keeps grounding checks and
  replay fixtures small.
- The limit lives in `tools/policy.py` (`POLICY_TEXT_LIMIT`) and is covered by
  a test.
