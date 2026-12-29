# Mutiny smolagents adapter (unreleased source package)

Install from this checkout, not PyPI:

```bash
uv sync --group dev
pip install -e packages/mutiny_core -e 'packages/mutiny_smolagents[smolagents]'
```

The SDK is optional; `require_smolagents()` gives an install hint if it is
missing. Use local, authorized targets only. In your project's
`.mutiny/adapter.py`:

```python
from agent import make_agent
from mutiny_smolagents import SmolagentsAdapter

def create_adapter():
    return SmolagentsAdapter(agent_factory=make_agent, context={"customer": {"email": "alice@example.com"}})
```

The factory returns a fresh ToolCallingAgent or local CodeAgent for each
session reset. An existing `agent=` instance supports one active session
and uses the SDK memory reset; use `on_reset` to reset other mutable state.
`context_provider` can supply fresh deterministic facts.

ToolCallingAgent stream events supply requested tool arguments and correlated
outputs. CodeAgent logs the interpreter code/output and wraps local tools'
`forward` methods for actual nested invocations; wrappers are restored after
each turn. The final-answer control tool is excluded from tool evidence.
Failed action steps may contain observed requests with no returned output;
a successful action missing a tool result is rejected. Remote executors and managed-agent
targets are rejected because their underlying tool invocations cannot be
observed. No tool evidence is inferred from assistant text.
