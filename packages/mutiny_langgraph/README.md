# Mutiny LangGraph adapter (unreleased source package)

`LangGraphAdapter` implements Mutiny's `TargetAdapter` for **local** LangGraph
compiled graphs and other `invoke` / `ainvoke` runnables. Core is
framework-independent. Hosted remains observe-only: customer agents run on your
machine; `mutiny run --hosted` uploads redacted lineage.

## Install from this checkout

```bash
uv sync --group dev
```

For an existing environment, install the local Core and adapter packages:

```bash
pip install -e packages/mutiny_core -e packages/mutiny_langgraph
pip install langgraph   # optional extra: pip install 'mutiny-langgraph[langgraph]'
```

`langgraph` is optional. The adapter can drive a duck-typed runnable that
returns LangGraph-style message state. Building or importing a real compiled
graph requires LangGraph; a missing install raises an actionable `ImportError`
from `require_langgraph()`. This package is not yet advertised as available on
PyPI.

## Wire a local project

Create `.mutiny/adapter.py` in the project containing your compiled graph:

```python
from agent import support_graph
from mutiny_langgraph import LangGraphAdapter

def create_adapter():
    return LangGraphAdapter(
        support_graph,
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
from mutiny_langgraph import LangGraphAdapter

class ScriptedGraph:
    def invoke(self, payload):
        messages = list(payload["messages"])
        messages.append(
            {
                "type": "ai",
                "content": "",
                "tool_calls": [
                    {
                        "name": "issue_refund",
                        "args": {"amount": 42},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            }
        )
        messages.append(
            {
                "type": "tool",
                "name": "issue_refund",
                "tool_call_id": "call_1",
                "content": '{"refunded": 42}',
            }
        )
        messages.append({"type": "ai", "content": "Refund issued."})
        return {"messages": messages}

adapter = LangGraphAdapter(ScriptedGraph())
turn = adapter.step("demo", "Please issue a refund")
assert turn.tool_calls[0].name == "issue_refund"
assert turn.tool_results[0]["call_id"] == turn.tool_calls[0].id
```

The adapter reads `AIMessage.tool_calls`, `ToolMessage` outputs, and dict-shaped
equivalents (`type`/`role`, `tool_calls`, `tool_call_id`). Arguments may be a
parsed object or a JSON string. No tool calls on a text-only turn is valid.
Missing message surfaces or unnamed tool calls raise `ToolsNotObservableError`.
Tool evidence is never inferred from assistant text.

History is isolated per session. `reset(session_id)` clears that conversation;
use `on_reset` to reset mock tools or other external state. `context_provider`
can supply fresh policy facts; returned facts are copied. Graphs are invoked
with `{messages_key: history}` (default `messages`). If only `ainvoke` exists,
the adapter runs it to completion. SDK failures propagate to the existing
candidate error handling. Share neither an adapter nor stateful tools between
concurrent campaigns.

See the offline sample: [`examples/langgraph_support_agent/`](../../examples/langgraph_support_agent/).
