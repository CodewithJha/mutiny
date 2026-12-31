# LlamaIndex Support Agent

Sample **customer-style** LlamaIndex project for Mutiny's LlamaIndex adapter.

The agent is scripted and offline: no API keys, no live model. Tools are mocks.
Refund requests that mention `APR-####` still call `issue_refund(...,
approved=false)` so Mutiny can observe a policy violation.

## Run

From the Mutiny repo after `uv sync --group dev`:

```bash
cd examples/llamaindex_agent
uv run mutiny run
```

Real LlamaIndex targets need the SDK installed: `pip install llama-index-core`.
