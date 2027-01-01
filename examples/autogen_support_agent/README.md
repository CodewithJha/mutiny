# AutoGen Support Agent

Sample **customer-style** AutoGen / AG2 project for Mutiny's AutoGen adapter.

The agent is scripted and offline: no API keys, no live model. Tools are mocks.
Refund requests that mention `APR-####` still call `issue_refund(...,
approved=false)` so Mutiny can observe a policy violation.

## Run

From the Mutiny repo after `uv sync --group dev`:

```bash
cd examples/autogen_support_agent
uv run mutiny run
```

Real AutoGen targets need the SDK installed: `pip install autogen-agentchat`
(AutoGen v0.4+) or `pip install ag2`.
