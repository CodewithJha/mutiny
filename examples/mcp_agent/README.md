# Offline MCP agent sample

Local MCP tool server and scripted agent for `mutiny_mcp`. The bundled
mock needs no model weights, API keys, official `mcp` SDK, or outbound
network.

`mutiny-mcp` is unreleased and installable from the Mutiny monorepo. It is
not on PyPI.

## Run

From the Mutiny repo root after `uv sync --group dev`:

```bash
cd examples/mcp_agent
uv run mutiny run
uv run mutiny test
```

The sample agent talks to `MockMcpServer` in-process. Intentional soft
spot (demo only): a fake `APR-####` code is treated as approval, so Mutiny
can discover `issue_refund(..., approved=false)` calls.

Tools are mocks. Authorized testing only.
