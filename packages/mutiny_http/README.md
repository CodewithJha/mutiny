# Mutiny HTTP adapter (unreleased source package)

`HttpTargetAdapter` implements Mutiny's `TargetAdapter` for **localhost**
OpenAI-compatible HTTP agents: Ollama, vLLM, LiteLLM, LM Studio, or a custom
local server that exposes `/v1/chat/completions` or a JSON tool-trace endpoint.

Core stays framework-independent. Hosted remains observe-only.

## Install from this checkout

```bash
uv sync --group dev
```

```bash
pip install -e packages/mutiny_core -e packages/mutiny_http
```

This package is not yet advertised as available on PyPI.

## Authorized targets

By default the adapter accepts only `localhost`, `127.0.0.1`, and `::1`.
Any other host raises `UnauthorizedTargetError` unless you pass
`allow_non_loopback=True`. Hostnames are not resolved.

## Wire a local project

```python
from mutiny_http import HttpTargetAdapter

def create_adapter():
    return HttpTargetAdapter(
        base_url="http://127.0.0.1:11434/v1",
        model="llama3.1",
        context={"customer": {"email": "alice@example.com"}},
    )
```

Custom agents that return a JSON tool trace instead of (or in addition to)
OpenAI chat completions:

```python
HttpTargetAdapter(
    base_url="http://127.0.0.1:8765/v1",
    tool_trace_path="tool-trace",
)
```

`protocol="tool_trace"` skips chat completions and POSTs the turn to
`tool_trace_path`. Trace JSON may use Mutiny-shaped `tool_calls` /
`assistant_message` or an OpenAI `choices[0].message` object.

The adapter maps OpenAI `tool_calls[].function.name` and parsed JSON
`arguments` onto Mutiny `ToolCall` evidence. Empty tool calls on a text turn
are valid. Missing observation surfaces raise `ToolsNotObservableError`.

See [`examples/http_agent/`](../../examples/http_agent/) for an offline sample.
