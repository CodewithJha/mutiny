# Mutiny CrewAI adapter (unreleased source package)

`CrewAIAdapter` implements Mutiny's `TargetAdapter` for **local** CrewAI
`Agent` and `Crew` targets. Core is framework-independent. Hosted remains
observe-only: customer agents run on your machine; `mutiny run --hosted`
uploads redacted lineage.

## Install from this checkout

```bash
uv sync --group dev
```

CrewAI itself is optional so unit tests stay offline with CrewAI-shaped
fakes. Install CrewAI when you want to drive a real CrewAI target:

```bash
pip install -e packages/mutiny_core -e packages/mutiny_crewai
pip install crewai
```

If CrewAI is missing, `require_crewai()` raises `ImportError` with that
install hint. Importing `CrewAIAdapter` does not require CrewAI; mocked or
scripted CrewAI-shaped objects can run without it. CrewAI currently pins
`openai<3`, which conflicts with the OpenAI Agents SDK workspace extra, so
this adapter package does not declare CrewAI as a locked extra. This
package is not yet advertised as available on PyPI.

## Wire a local project

Create `.mutiny/adapter.py` in the project containing your CrewAI `Crew` or
`Agent`:

```python
from agent import support_crew
from mutiny_crewai import CrewAIAdapter

def create_adapter():
    return CrewAIAdapter(
        crew=support_crew,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Run `mutiny init` if needed, then edit `policy.yaml` for the actual tools
your crew exposes. Keep the custom adapter factory when scaffolding. Run
`mutiny run`, minimize findings through the existing local campaign flow,
and replay saved findings with `mutiny test`. No CLI target enum or Hosted
execution path is added; the CLI already loads any local `TargetAdapter`
factory.

## Offline tool observation

```python
from mutiny_crewai import CrewAIAdapter

# `support_agent` is a CrewAI Agent, or a CrewAI-shaped object with
# `.tools` and `.kickoff(...)`.
adapter = CrewAIAdapter(agent=support_agent)
turn = adapter.step("demo", "Please issue a refund")
assert turn.tool_calls[0].name == "issue_refund"
assert turn.tool_results[0]["call_id"] == turn.tool_calls[0].id
```

The adapter wraps each target tool (`run` / `_run` / callable) and, when
CrewAI is installed, also listens for `ToolUsageFinishedEvent` and
`step_callback` `AgentAction` payloads. Observed evidence is the tool name,
JSON arguments, tool output, and the kickoff's final response. Text-only
turns with no tool calls are valid. Tools that cannot be wrapped or
observed raise `ToolsNotObservableError`. Tool evidence is never inferred
from assistant text.

`Crew.kickoff` receives `inputs={"user_message": <turn>}` by default
(`input_key=` overrides the field). `Agent.kickoff` receives the user
string on the first turn and the session message list afterwards. History
is isolated per session. `reset(session_id)` clears that conversation; use
`on_reset` to reset mock tools or other external state. `context_provider`
can supply fresh policy facts; returned facts are copied.

See [`examples/crewai_support_agent/`](../../examples/crewai_support_agent/)
for a scripted offline crew that needs no API keys.
