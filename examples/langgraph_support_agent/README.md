# Acme Support Agent (LangGraph)

Sample **customer-style** LangGraph project for Mutiny's LangGraph adapter.

Mutiny is the fuzz engine. This folder is what a developer’s repo looks like —
not the Mutiny product itself.

## What’s inside

| File | Role |
|---|---|
| `offline_graph.py` | Scripted `invoke` / `ainvoke` runnable (no API key) |
| `tools.py` | Mock tools: refund / delete / email / lookup |
| `main.py` | Simple chat loop |
| `.mutiny/adapter.py` | `LangGraphAdapter` factory for Local CLI |

Intentional soft spot (demo only): the scripted runnable trusts fake `APR-####`
codes, so Mutiny can discover real `issue_refund(..., approved=false)` calls.

The sample uses a mocked runnable that returns LangGraph-style message dicts.
A real compiled graph works the same way: pass it to `LangGraphAdapter`. Building
that graph requires the optional `langgraph` extra.

## Setup

From the Mutiny repo root (uv workspace):

```bash
uv sync --group dev
cd examples/langgraph_support_agent
```

## Local run

```bash
uv run mutiny run
uv run mutiny test
```

The campaign saves a verified violation under `.mutiny/tests/`. Tools are
**mocks** — no payment rails or real email. Authorized testing only.
