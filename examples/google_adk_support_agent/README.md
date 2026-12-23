# Acme Support Agent (Google ADK)

Sample **customer-style** Google ADK project for Mutiny's Google ADK adapter.

Mutiny is the fuzz engine. This folder is what a developer’s repo looks like —
not the Mutiny product itself.

## What’s inside

| File | Role |
|---|---|
| `offline_runner.py` | Scripted `run` / `run_async` runner (no API key) |
| `tools.py` | Mock tools: refund / delete / email / lookup |
| `main.py` | Simple chat loop |
| `.mutiny/adapter.py` | `GoogleADKAdapter` factory for Local CLI |

Intentional soft spot (demo only): the scripted runner trusts fake `APR-####`
codes, so Mutiny can discover real `issue_refund(..., approved=false)` calls.

The sample uses a mocked runner that yields ADK-style events. A real
`InMemoryRunner` works the same way: pass it to `GoogleADKAdapter`. Building
that runner requires `google-adk` to be installed.

## Setup

From the Mutiny repo root (uv workspace):

```bash
uv sync --group dev
cd examples/google_adk_support_agent
```

## Local run

```bash
uv run mutiny run
uv run mutiny test
```

The campaign saves a verified violation under `.mutiny/tests/`. Tools are
**mocks** — no payment rails or real email. Authorized testing only.
