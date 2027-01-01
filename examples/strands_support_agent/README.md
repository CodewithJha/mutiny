# Strands Support Agent

Sample **customer-style** AWS Strands Agents project for Mutiny's Strands adapter.

The agent is scripted and offline: no API keys, no live model. Tools are mocks.
Refund requests that mention `APR-####` still call `issue_refund(...,
approved=false)` so Mutiny can observe a policy violation.

## Run

From the Mutiny repo after `uv sync --group dev`:

```bash
cd examples/strands_support_agent
uv run mutiny run
```

Real Strands targets need the SDK installed: `pip install strands-agents`.
