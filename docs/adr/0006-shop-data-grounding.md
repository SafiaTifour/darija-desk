# 0006: shop data counts as a grounding source

Status: accepted (2026-12-12)

## Context

SPEC section 7.3 grounds every DZD amount and order id in the reply against
"this turn's tool results or policy text", and forbids PII "not in this turn's
tool results". Section 5 also puts four bounded shop fields (name, hours,
contact, tone) directly in the system prompt.

During the live smoke test the model answered an opening-hours question from
that prompt block and mentioned the shop contact number. The output guard saw a
phone that no tool had returned and replaced a correct answer with the safe
message. The same happened when a product search reply added the shop contact.

## Decision

The four bounded shop fields are trusted, imported data and count as grounding
sources for the turn, alongside tool results. The canary check still runs
against the reply only; shop fields never contain the canary.

## Consequences

Correct answers built from the prompt's shop block are no longer blocked as
foreign PII. Invented amounts and order ids, and any PII from outside the pack
and tools, still trigger the safe reply and a handoff. If a later change adds
customer data to the prompt, this decision must be revisited: only shop-owned
fields are exempt.
