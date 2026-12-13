# ADR 0009: no agent framework

- Status: accepted
- Date: 2026-12-12

## Context

LangChain, LlamaIndex, CrewAI and similar frameworks provide prompt templating,
tool dispatch and agent loops. The project needs exact control over what leaves
the process: the determinism of the loop, the one-repair rule, the step
limit, the per-turn canary and the trace spans are security properties, not
convenience features. A framework would also add a large dependency surface to
audit and pin.

## Decision

The agent loop, tool registry, prompt assembly, retry and breaker logic are
written in this repository against the OpenAI-compatible chat API
(`openai` SDK only) and Pydantic. Domain ports (`domain/ports.py`) keep the loop
independent of SQLite, FastAPI, Telegram and Streamlit.

## Consequences

- Every step of a turn is explicit in `agent/loop.py`, so resilience tests can
  inject a malformed tool call, a slow provider or a model-driven escalation at
  a known point.
- Tool schemas, arguments and validation errors are ours to bound
  (`tools/registry.py`), which keeps the attack surface small.
- The cost is maintenance: new provider features are implemented rather than
  inherited, and the loop must stay under the function-size and typing rules.
