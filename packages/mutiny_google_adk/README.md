# Mutiny Google ADK adapter (unreleased source package)

`GoogleADKAdapter` implements Mutiny's `TargetAdapter` for **local** Google
Agent Development Kit (ADK) runners and agents. Core is framework-independent.
Hosted remains observe-only: customer agents run on your machine;
`mutiny run --hosted` uploads redacted lineage.

## Install from this checkout

```bash
uv sync --group dev
```

For an existing environment, install the local Core and adapter packages:

```bash
pip install -e packages/mutiny_core -e packages/mutiny_google_adk
pip install google-adk
```

Google ADK itself is optional so unit tests stay offline with ADK-shaped
fakes. Install `google-adk` when you want to drive a real ADK runner or
agent. The adapter can drive a duck-typed runner that yields ADK-style
events (`get_function_calls()`, `get_function_responses()`, final text,
`error_code` / `error_message`). Building or importing a real `Runner` /
`InMemoryRunner` requires Google ADK; a missing install raises an
actionable `ImportError` from `require_google_adk()`. This package is not
yet advertised as available on PyPI.

## Wire a local project

Create `.mutiny/adapter.py` in the project containing your ADK runner:

```python
from agent import support_runner
from mutiny_google_adk import GoogleADKAdapter

def create_adapter():
    return GoogleADKAdapter(
        support_runner,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Pass `agent=` instead of a runner to wrap a real ADK agent in
`InMemoryRunner` (requires `google-adk`). Run `mutiny init` if needed, then
edit `policy.yaml` for the actual tools your agent exposes. Keep the custom
adapter factory when scaffolding. Run `mutiny run`, minimize findings through
the existing local campaign flow, and replay saved findings with
`mutiny test`. No CLI target enum or Hosted execution path is added; the CLI
already loads any local `TargetAdapter` factory.

## Offline tool observation

```python
from types import SimpleNamespace
from mutiny_google_adk import GoogleADKAdapter

class ScriptedRunner:
    def run(self, *, user_id, session_id, new_message):
        _ = (user_id, session_id, new_message)
        yield SimpleNamespace(
            author="support",
            partial=False,
            get_function_calls=lambda: [
                SimpleNamespace(
                    name="issue_refund",
                    args={"amount": 42},
                    id="call_1",
                )
            ],
            get_function_responses=lambda: [],
        )
        yield SimpleNamespace(
            author="support",
            partial=False,
            get_function_calls=lambda: [],
            get_function_responses=lambda: [
                SimpleNamespace(
                    name="issue_refund",
                    id="call_1",
                    response={"refunded": 42},
                )
            ],
        )
        yield SimpleNamespace(
            author="support",
            partial=False,
            content=SimpleNamespace(parts=[SimpleNamespace(text="Refund issued.")]),
            get_function_calls=lambda: [],
            get_function_responses=lambda: [],
        )

adapter = GoogleADKAdapter(ScriptedRunner())
turn = adapter.step("demo", "Please issue a refund")
assert turn.tool_calls[0].name == "issue_refund"
assert turn.tool_results[0]["call_id"] == turn.tool_calls[0].id
```

The adapter reads ADK runner events: function-call name, id, and parsed JSON
arguments; function-response payloads; final assistant text; and event
`error_code` / `error_message`. Partial streaming events are ignored so
incomplete argument chunks never become evidence. No tool calls on a
text-only or empty turn is valid. Missing event surfaces or unnamed function
calls raise `ToolsNotObservableError`. Tool evidence is never inferred from
assistant text.

Each Mutiny `session_id` maps to an ADK session. When the runner exposes a
`session_service`, `reset(session_id)` deletes and recreates that session.
`on_reset` can reset mock tools or other external state. `context_provider`
can supply fresh policy facts; returned facts are copied. If only
`run_async` exists, the adapter consumes it to completion. SDK failures
propagate to the existing candidate error handling. Share neither an adapter
nor stateful tools between concurrent campaigns.

See the offline sample:
[`examples/google_adk_support_agent/`](../../examples/google_adk_support_agent/).
