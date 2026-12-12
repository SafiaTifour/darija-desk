# 3. GitHub secret scanning starts when the repository becomes public

Date: 2026-12-12

Status: accepted

## Context

SPEC 11.1 asks for secret scanning with push protection and private
vulnerability reporting. GitHub does not offer those features on private
repositories without a paid security product, while the same section requires
the repository to stay private until the M8 audit.

## Decision

Keep the repository private until M8. Enforce secret hygiene with gitleaks in
the pre-commit hook and in the `security` CI job. Enable GitHub secret
scanning, push protection and private vulnerability reporting as part of the
M8 public-release checklist.

## Consequences

The GitHub-native controls appear at M8; the gitleaks gate is active from the
first pull request and covers the full history at the M8 audit.
