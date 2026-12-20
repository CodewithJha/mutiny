# Anthropic Support Agent

Sample **customer-style** Anthropic tool-use project for Mutiny's Anthropic
adapter. The agent is scripted and offline: no `ANTHROPIC_API_KEY` is required.

Intentional soft spot (demo only): the script trusts fake `APR-####` codes, so
Mutiny can discover `issue_refund(..., approved=false)` calls.

## Setup

From the Mutiny repo root:

```bash
uv sync --group dev
cd examples/anthropic_support_agent
uv run mutiny run
uv run mutiny test
```

The first `mutiny test` is expected to **FAIL** for `refund_limit` while the
sample still trusts approval strings. Flip `enforce_refund_policy=True` in
`.mutiny/adapter.py` and replay to get **PASS**.

Tools are mocks. Authorized testing only.
