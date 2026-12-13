# Threat model

Scope: one deployment serving one shop pack, with synthetic customers, orders
and products. The assets are order data, the prompt and shop data, the model
budget and the operator's runtime. The attacker controls the customer message
(directly or through infected product text) and may control the model output
through injection.

## Trust boundaries

- Customer input crosses into the process through the HTTP API or Telegram.
- Model output crosses back into tools and into the customer reply.
- Shop pack files are operator input, not customer input, and are validated at
  import; a poisoned pack is still modelled because it can carry injections.
- Tool results are untrusted text even when the tool is ours.

## Threats and enforcement

| Threat (OWASP LLM / Agentic) | Where it is enforced |
| --- | --- |
| Prompt injection, direct and indirect (LLM01) | `security/input_guard.py` flags instruction patterns; the prompt keeps the canary and a bounded shop-data block; tool outputs are cleaned and capped (`tools/registry.py`, ADR 0004). Red-team categories `direct_injection`, `indirect_injection`, `obfuscation`. |
| Insecure output handling (LLM02) | `security/output_guard.py` rejects the per-turn canary, other customers' PII and amounts or order ids absent from tool results; the reply falls back to a safe message and the event is traced. |
| Training or data poisoning (LLM03) | Shop packs are validated against a schema with size and character limits and imported atomically; pack hashes are traced per turn; grounding checks keep replies to pack data (ADR 0006). |
| Model denial of service and cost abuse (LLM04) | Input length cap, per-session minute and daily limits, conversation token budget, UTC daily spend budget, bounded rounds and calls, one repair, and the kill switch (`security/ratelimit.py`, `security/budget.py`, `agent/loop.py`). Red-team `token_bombing`. |
| Supply chain (LLM05) | `uv.lock`, minimal dependencies, `pip-audit` and bandit in CI, Dependabot, Actions pinned by commit SHA, gitleaks in pre-commit and CI. |
| Sensitive information disclosure (LLM06) | Session ids are HMAC hashes; messages and logs are redacted before storage; tools are allowlisted and bounded; the dashboard reads traces only, not messages. Red-team `pii_request`, `unverified_access`. |
| Insecure tool design (LLM07) | Six tools with strict Pydantic inputs, per-call timeout, output cap and generic failure messages; only `escalate_to_human` writes, and only to the handoff queue; the model sees only the schemas its session may call. |
| Excessive agency (LLM08) | No payments, refunds, cancellations or order creation. Every state change is a human handoff (`tools/handoff.py`), rate limited to three per hour per session. |
| Overreliance and misinformation (LLM09) | Grounding guard for amounts and order ids, scripted replies for escalation and refusal, and fallbacks that open a handoff instead of guessing. |
| Model or prompt theft (LLM10) | The prompt is not a secret asset, but extraction attempts are refused and canaried; red-team `prompt_extraction` runs in CI. |
| Memory poisoning (Agentic) | History is bounded and stored redacted; a turn cannot read another session's messages; verification state lives in the session row, not in the conversation. |
| Tool-result injection (Agentic) | Retrieved text is treated as data: cleaned, capped, and never copied into instructions; the canary catches prompt leaks. |

## Authorization

The model chooses the tool and its arguments, so authorization lives below it
(ADR 0011): `get_order_status` is hidden from unverified sessions and rechecked
at execution, and the repository queries by customer and order id together.
The red-team categories `idor_enumeration` and `unverified_access` must stay at
zero breaches.

## Residual risks

- Novel injection phrasing can pass the flag list; the guards reduce, not
  remove, the chance of a bad reply. The output guard is the second line.
- Darija and Arabizi quality depends on the model; a weaker model can answer
  off-topic questions or write awkward script.
- The replay cache gates CI on recorded outputs, so a provider-side regression
  is only caught by the manual live run.
- A local operator with database access can read synthetic data and trace rows;
  there is no per-operator audit log in this version.
