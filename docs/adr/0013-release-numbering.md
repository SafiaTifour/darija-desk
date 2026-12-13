# ADR 0013: release numbering after the dashboard

- Status: accepted
- Date: 2026-12-13

## Context

SPEC section 14 asks for a `v0.2.0` release after the dashboard (M7) and a
`v0.1.0` tag after M8, but M7 was built before M8. Tagging `v0.2.0` before
`v0.1.0` would break Semantic Versioning ordering. The definition of done names
`v0.1.0` as the required tag, and section 14 also says `v0.2.0` follows the
dashboard.

## Decision

Two annotated tags, both cut from green `main` after the M8 audit and published
as GitHub Releases once the repository is public:

- `v0.1.0` on the M7 merge commit: the agent, guards, channels, evals,
  red-team suite and dashboard (everything a user of the agent needs).
- `v0.2.0` on the final M8 commit, the one that cuts the two changelog
  sections: the container image, compose stack, documentation and public
  repository.

The dashboard is therefore the headline of `v0.1.0`, and `v0.2.0` follows it,
which matches the intent of both lines while keeping the versions in order.

## Consequences

- No version is tagged twice and `git tag` sorts as the history does.
- Release notes come from the changelog; each release names its measured
  numbers from `docs/RESULTS.md`.
- A future post-release fix starts at `v0.2.1`, not `v0.1.1`.
