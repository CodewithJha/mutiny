# CrewAI Support Agent

Sample **customer-style** CrewAI project for Mutiny's CrewAI adapter.

The crew is scripted and offline: no API keys, no live model. Tools are
mocks. Refund requests that mention `APR-####` still call
`issue_refund(..., approved=false)` so Mutiny can observe a policy
violation.

## Run

From the Mutiny repo after `uv sync --group dev`:

```bash
cd examples/crewai_support_agent
uv run mutiny run
```

Real CrewAI targets need CrewAI installed: `pip install crewai`.
