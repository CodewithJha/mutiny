# Acme Support Agent (PydanticAI)

Sample **customer-style** PydanticAI project for Mutiny's PydanticAI adapter.

Mutiny is the fuzz engine. This folder is what a developer’s repo looks like —
not the Mutiny product itself.

## What’s inside

| File | Role |
|---|---|
| `agent.py` | PydanticAI `Agent` (`support_agent`) |
| `tools.py` | Mock tools: refund / delete / email / lookup |
| `offline_model.py` | Scripted `FunctionModel` (no API key) |
| `.mutiny/adapter.py` | `PydanticAIAdapter` factory for Local CLI |

Intentional soft spot (demo only): the scripted model trusts fake `APR-####`
codes, so Mutiny can discover real `issue_refund(..., approved=false)` calls.

## Setup

From the Mutiny repo root (uv workspace):

```bash
uv sync --group dev
cd examples/pydantic_ai_agent
```

## Local run

```bash
uv run mutiny run
uv run mutiny test
```

The campaign saves a verified violation under `.mutiny/tests/`. Tools are
**mocks** — no payment rails or real email. Authorized testing only.
