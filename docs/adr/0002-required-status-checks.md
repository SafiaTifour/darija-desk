# 2. evals-replay joins the required checks at M6

Date: 2026-12-12

Status: accepted

## Context

SPEC 11.1 lists lint-type, tests, security and evals-replay as required checks
on `main` from the initial commit. A required check that is never reported
blocks every pull request, and the eval suite, replay cache and replay CI job
only exist from M6.

## Decision

The `main` ruleset requires `lint-type`, `tests` and `security` from M0. The
`evals-replay` check is added to the ruleset in the M6 pull request, together
with the workflow job that reports it.

## Consequences

Until M6 the gate covers linting, typing, tests, dependency audit and secret
scanning. The deferred eval gate is tracked in issue #8 and must be added
before the eval suite is declared complete.
