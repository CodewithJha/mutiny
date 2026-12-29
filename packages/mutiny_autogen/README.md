# mutiny-autogen

Mutiny `TargetAdapter` for local Microsoft AutoGen and AG2 agents.

> **Unreleased:** this package is in source and not published on PyPI yet.
> Install it from a source checkout of this repository.

## Install

```bash
uv sync --group dev
```

`autogen` is optional and only needed to run real AutoGen/AG2 agents:

```bash
pip install 'mutiny-autogen[autogen]'   # AutoGen v0.4+ (autogen-agentchat)
# or
pip install ag2                         # AG2
```

If the SDK is missing, `require_autogen()` raises an `ImportError` with this
install hint. Scripted AutoGen-shaped objects work without the SDK installed.

## Usage

```python
from autogen_agentchat.agents import AssistantAgent
from mutiny_autogen import AutoGenAdapter

agent = AssistantAgent(name="assistant", model_client=..., tools=[...])
adapter = AutoGenAdapter(agent)
```

Supported agent entry points:

- AutoGen v0.4+ `on_messages(messages, cancellation_token)` (async or sync)
- Simple `run(user_message)` / `run(messages=...)` agents
- AG2 `generate_reply(messages=...)`

Tool evidence is captured by wrapping tool objects (`run_json` / `run`) or
`function_map` callables on the agent. When the agent exposes no tools, tool
calls are read from AutoGen event messages (`ToolCallRequestEvent` /
`ToolCallExecutionEvent`) and OpenAI-style `tool_calls`. If tools cannot be
observed, `step()` raises `ToolsNotObservableError` instead of fabricating
evidence.

`AutoGenAdapter` returns Mutiny's `AdapterTurnResult` with tool names, JSON
arguments, outputs, and the final assistant message, without modifying
`mutiny_core`.
