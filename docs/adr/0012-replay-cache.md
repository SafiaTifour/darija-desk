# ADR 0012: replay cache for deterministic CI

- Status: accepted
- Date: 2026-12-12

## Context

The eval and red-team gates run on every pull request and must be fast, cheap
and reproducible. Calling a live provider would make CI depend on network
health, quota and model updates: a green run could fail because a provider
throttled or changed behaviour, and results would not be comparable across
commits. Yet the suites must still exercise the real prompt, tools and guards.

## Decision

The LLM client takes a cache mode (`live`, `record`, `replay`). A cache entry is
keyed by `sha256` of the cache version, model, messages, tools, temperature and
max tokens, so any change to the prompt, the tool schemas or the model
invalidates the matching entries instead of silently reusing stale answers.

- `record` runs against the provider and writes the response JSON with sorted
  keys; an existing entry is reused, so re-recording only fills gaps.
- `replay` never reaches the provider and raises `ReplayCacheMiss` on a missing
  entry, which fails the run. The CI job therefore runs the real loop, tools and
  guards over recorded model outputs.

## Consequences

- CI is deterministic and costs nothing; the cache under `evals/cache/` is about
  0.6 MB and committed (the one allowed fixture exception).
- A prompt, tool or guard change requires re-recording and reviewing the cache
  diff in the same pull request, with before and after numbers in the
  description.
- The trade-off: replay cannot catch a provider-side regression. The manual
  `live-evals.yml` workflow exists for that, and M8 documents the gap.
