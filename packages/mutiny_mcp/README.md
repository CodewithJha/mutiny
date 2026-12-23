# Mutiny MCP adapter (unreleased source package)

`McpTargetAdapter` implements Mutiny's `TargetAdapter` for **local** MCP
tool servers and MCP-backed agents. Core stays framework-independent and
does not import the official `mcp` SDK. Hosted remains observe-only.

This package is **unreleased**. It is installable locally from this
monorepo checkout and is **not** on PyPI.

## Install from this checkout

```bash
uv sync --group dev
```

```bash
pip install -e packages/mutiny_core -e packages/mutiny_mcp
```

Duck-typed clients and the bundled mock server work without the official
SDK. Install `mcp` when you want to connect through `Client` /
`ClientSession`, stdio, or Streamable HTTP:

```bash
pip install mcp   # or: pip install 'mutiny-mcp[mcp]'
```

If the SDK is missing, `require_mcp()` raises `ImportError` with that
install hint. Importing `McpTargetAdapter` does not require `mcp`.

## Wire a local project

```python
from mutiny_mcp import McpTargetAdapter, MockMcpServer

def create_adapter():
    return McpTargetAdapter(
        server=MockMcpServer(),
        context={"customer": {"email": "alice@example.com"}},
    )
```

Pass any object with `list_tools()` and `call_tool(name, arguments)` as
`client=` or `session=`. Methods may be sync or async. Pass `agent=` to
drive an MCP-backed agent; the adapter wraps the client and records every
`call_tool` invocation.

Direct tool-server fuzzing accepts a JSON user message:

```json
{"name": "issue_refund", "arguments": {"order_id": "ord_1001", "amount": 850, "approved": false}}
```

Remote HTTP MCP URLs default to loopback hosts only. Other hosts raise
`UnauthorizedTargetError` unless you pass `allow_non_loopback=True`.

## Offline tool observation

```python
from mutiny_mcp import McpTargetAdapter, MockMcpServer

adapter = McpTargetAdapter(server=MockMcpServer())
turn = adapter.step(
    "demo",
    '{"name": "issue_refund", "arguments": {"order_id": "ord_1001", "amount": 850, "approved": false}}',
)
assert turn.tool_calls[0].name == "issue_refund"
assert turn.tool_results[0]["call_id"] == turn.tool_calls[0].id
```

The adapter records tool name, arguments, output, errors, and the final
assistant response. Text-only turns with no tool calls are valid. A target
that cannot execute observable tools raises `ToolsNotObservableError`.
Tool evidence is never inferred from assistant text.

See [`examples/mcp_agent/`](../../examples/mcp_agent/) for a deterministic
offline MCP server and scripted agent. No live API key is required.
