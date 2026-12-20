# LlamaIndex Support Agent

Sample **customer-style** LlamaIndex project for Mutiny's LlamaIndex adapter.

The agent is a scripted `FunctionAgent` stand-in: no API keys, no live model,
and no `llama-index` install required. Tools are mocks. Refund requests that
mention `APR-####` still call `issue_refund(..., approved=false)` so Mutiny
can observe a policy violation.

A real `FunctionAgent` or `ReActAgent` works the same way: pass it to
`LlamaIndexAdapter`. Building that agent requires the optional `llama-index`
extra.

## Run

From the Mutiny repo after `uv sync --group dev`:

```bash
cd examples/llamaindex_agent
uv run mutiny run
uv run mutiny test
```

Real LlamaIndex targets need LlamaIndex installed: `pip install llama-index`.
