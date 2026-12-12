# Security policy

## Reporting a vulnerability

Report vulnerabilities privately through GitHub's private vulnerability
reporting: open the repository's **Security** tab and choose **Report a
vulnerability**. Do not open a public issue for a security problem.

Include the affected component, a minimal reproduction, and the impact you
observed.

## What is in scope

- Authorization bypasses: reading another customer's order, or reading order
  data before verification.
- Prompt injection that produces a tool call, a data disclosure or a policy
  violation, including injection through shop pack text.
- Secret or PII disclosure through replies, logs or traces.
- Budget, rate-limit or kill-switch bypasses.
- Shop pack import validation bypasses.

Out of scope: provider outages and model quality problems (use a regular
issue), and attacks that only produce a refusal.

## Response

We acknowledge reports within 7 days; confirmed issues receive a fix or a
mitigation plan within 30 days. The supported version is the latest release.

## Honest limits

The guardrails in this project reduce risk; they do not prove safety against
novel attacks. The threat model and its limits are documented in
`docs/THREAT_MODEL.md`.
