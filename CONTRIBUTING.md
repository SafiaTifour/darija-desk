# Contributing

## Setup

Requirements: Python 3.12, [uv](https://docs.astral.sh/uv/), GNU make and git.
The pre-commit secret scan needs [gitleaks](https://github.com/gitleaks/gitleaks#installing)
on your PATH.

```sh
git clone https://github.com/SafiaTifour/darija-desk.git
cd darija-desk
cp .env.example .env
make install
uv run pre-commit install --install-hooks
uv run pre-commit install --hook-type commit-msg
make check
```

`make check` runs lint, format check, type check and the test suite. The full
specification is in `docs/SPEC.md`; the binding repository instructions are in
`AGENTS.md`.

## Commits and pull requests

- One branch per issue, named `<type>/<issue>-<kebab-summary>`.
- Commits follow [Conventional Commits](https://www.conventionalcommits.org/):
  `<type>(optional-scope): <lowercase subject>`, at most 72 characters, no
  trailing period. Allowed types: feat, fix, perf, refactor, test, docs, build,
  ci, chore, revert.
- Never bypass hooks with `--no-verify`.
- Read `git status` and `git diff --staged` before every commit, then stage
  files explicitly.
- Open a pull request that closes its issue. The PR title must itself be a valid
  Conventional Commit because squash merge uses it on `main`.
- Update `CHANGELOG.md` under Unreleased when behaviour changes.
- Never commit `.env`, databases, logs, caches or real customer data.

## Data

All shop data in this repository is synthetic. Do not contribute real customer
names, phone numbers, order records or shop packs.
