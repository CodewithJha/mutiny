# mutiny-strands

Mutiny `TargetAdapter` for local AWS Strands Agents (`Agent`) tool-calling
runs.

## Install

This package is in source and not published on PyPI yet. Install it from a
source checkout of this repository:

```bash
uv sync --group dev
```

`strands-agents` is optional and only needed to run real Strands agents:

```bash
uv pip install strands-agents   # or: pip install 'mutiny-strands[strands]'
```

`strands_available()` reports whether the SDK is importable, and
`require_strands()` raises an actionable install hint when it is missing.

## Usage

```python
from strands import Agent
from mutiny_strands import StrandsAdapter

agent = Agent(model=..., tools=[...])
adapter = StrandsAdapter(
    agent=agent,
    context={"customer": {"id": "cust_alice", "email": "alice@example.com"}},
)
```

Each `step(session_id, user_message)` calls the agent and reads the Strands
message content blocks: `toolUse` (name, id, parsed JSON input) becomes a
Mutiny `ToolCall`, `toolResult` (id, status, content) becomes a tool result,
and the final `text` block becomes the assistant message. Tool evidence is
never inferred from assistant text. A Strands error result (`status="error"`)
keeps its status alongside the content.

`reset(session_id)` clears that session's history and empties the agent's
`messages` list so conversations do not bleed between campaigns. `on_reset`
can reset mock tools or other external state. `context_provider` can supply
fresh policy facts; returned facts are copied. Agents that cannot be called
(and expose no `invoke()`) or return no message surface raise
`ToolsNotObservableError`.

Scripted Strands-shaped agents work without the SDK installed, which is how
the offline unit tests run.
