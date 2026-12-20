# Mutiny LlamaIndex adapter (unreleased source package)

`LlamaIndexAdapter` implements Mutiny's `TargetAdapter` for **local** LlamaIndex
`FunctionAgent` and `ReActAgent` workflows. Core is framework-independent.
Hosted remains observe-only: customer agents run on your machine;
`mutiny run --hosted` uploads redacted lineage.

## Install from this checkout

```bash
uv sync --group dev
```

For an existing environment, install the local Core and adapter packages:

```bash
pip install -e packages/mutiny_core -e packages/mutiny_llamaindex
pip install llama-index   # optional extra: pip install 'mutiny-llamaindex[llamaindex]'
```

`llama-index` is optional. The adapter can drive a duck-typed agent that emits
LlamaIndex-style workflow events. Building or importing a real `FunctionAgent`
or `ReActAgent` requires LlamaIndex; a missing install raises an actionable
`ImportError` from `require_llamaindex()`. This package is not yet advertised as
available on PyPI.

## Wire a local project

Create `.mutiny/adapter.py` in the project containing your agent:

```python
from agent import support_agent
from mutiny_llamaindex import LlamaIndexAdapter

def create_adapter():
    return LlamaIndexAdapter(
        support_agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Run `mutiny init` if needed, then edit `policy.yaml` for the actual tools your
agent exposes. Keep the custom adapter factory when scaffolding. Run
`mutiny run`, minimize findings through the existing local campaign flow, and
replay saved findings with `mutiny test`. No CLI target enum or Hosted execution
path is added; the CLI already loads any local `TargetAdapter` factory.

## Offline tool observation

```python
from mutiny_llamaindex import LlamaIndexAdapter

# `support_agent` is a FunctionAgent, ReActAgent, or a LlamaIndex-shaped
# object with `.run(...)` that streams ToolCall / ToolCallResult events.
adapter = LlamaIndexAdapter(support_agent)
turn = adapter.step("demo", "Please issue a refund")
assert turn.tool_calls[0].name == "issue_refund"
assert turn.tool_results[0]["call_id"] == turn.tool_calls[0].id
```

The adapter streams `ToolCall` and `ToolCallResult` workflow events when the
handler exposes `stream_events()`. If a run has no stream, it reads
`AgentOutput.tool_calls` (`ToolCallResult` or `ToolSelection`) and legacy chat
`sources`. Observed evidence is the tool name, JSON arguments, tool output
(including `is_error` payloads), and the final assistant response. Text-only
turns with no tool calls are valid. Missing results or unnamed tool calls raise
`ToolsNotObservableError`. Tool evidence is never inferred from assistant text.
SDK failures propagate as `RuntimeError` to the existing candidate error
handling.

History is isolated per session and passed back as `chat_history`.
`reset(session_id)` clears that conversation; use `on_reset` to reset mock tools
or other external state. `context_provider` can supply fresh policy facts;
returned facts are copied. Share neither an adapter nor stateful tools between
concurrent campaigns.

See the offline sample: [`examples/llamaindex_agent/`](../../examples/llamaindex_agent/).
