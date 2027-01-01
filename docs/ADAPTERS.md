# Mutiny TargetAdapters

Mutiny Core is framework-independent. Each **TargetAdapter** drives one local
agent, records tool-call evidence, and returns an `AdapterTurnResult`. The CLI
loads `create_adapter()` from `.mutiny/adapter.py`; Hosted never executes that
file.

Policy is evaluated on observed tool names and JSON arguments. Adapters must
raise `ToolsNotObservableError` when tool calls cannot be captured. Evidence is
never inferred from assistant text. Authorized testing only: local / in-process
/ loopback targets.

Package READMEs remain the detailed reference. This page is the comparison
matrix and copy-paste quick start.

---

## Comparison matrix

| Adapter | Package | Import | Target | Tool evidence | Status | Sample |
|---|---|---|---|---|---|---|
| `openai-agents` | `mutiny-openai-agents` | `OpenAIAgentsAdapter` | OpenAI Agents SDK `Agent` | SDK run items (`function_call` / tool output) | **Shipped** (PyPI with `mutiny-ai` 0.2.0) | [`examples/openai_support_agent/`](../examples/openai_support_agent/) |
| `langgraph` | `mutiny-langgraph` | `LangGraphAdapter` | Compiled graph or `invoke` / `ainvoke` runnable | `AIMessage.tool_calls` + `ToolMessage` (or dict equivalents) | In source, unreleased | [`examples/langgraph_support_agent/`](../examples/langgraph_support_agent/) |
| `crewai` | `mutiny-crewai` | `CrewAIAdapter` | CrewAI `Crew` or `Agent` | Wrapped tools, `ToolUsageFinishedEvent`, `step_callback` | In source, unreleased | [`examples/crewai_support_agent/`](../examples/crewai_support_agent/) |
| `http` | `mutiny-http` | `HttpTargetAdapter` | Loopback OpenAI-compatible HTTP agent | Chat `tool_calls` or JSON tool-trace | In source, unreleased | [`examples/http_agent/`](../examples/http_agent/) |
| `pydantic-ai` | `mutiny-pydantic-ai` | `PydanticAIAdapter` | PydanticAI `Agent` | Validated function-tool events | In source, unreleased | [`examples/pydantic_ai_agent/`](../examples/pydantic_ai_agent/) |
| `anthropic` | `mutiny-anthropic` | `AnthropicTargetAdapter` | Anthropic tool-use loop or callable agent | `tool_use` / `tool_result` content blocks | In source, unreleased | [`examples/anthropic_support_agent/`](../examples/anthropic_support_agent/) |
| `google-adk` | `mutiny-google-adk` | `GoogleADKAdapter` | Google ADK `Runner` or agent | Runner function-call / function-response events | In source, unreleased | [`examples/google_adk_support_agent/`](../examples/google_adk_support_agent/) |
| `mcp` | `mutiny-mcp` | `McpTargetAdapter` | MCP tool server, session/client, or MCP-backed agent | Intercepted `call_tool` name, arguments, output, errors | In source, unreleased | [`examples/mcp_agent/`](../examples/mcp_agent/) |
| `llamaindex` | `mutiny-llamaindex` | `LlamaIndexAdapter` | LlamaIndex `FunctionAgent` / `ReActAgent` | Workflow `ToolCall` / `ToolCallResult` events | In source, unreleased | [`examples/llamaindex_agent/`](../examples/llamaindex_agent/) |
| `autogen` | `mutiny-autogen` | `AutoGenAdapter` | AutoGen v0.4 `AssistantAgent` or AG2 agent | Wrapped tool `run_json`/`run` or `function_map`, else `ToolCallRequestEvent` / `ToolCallExecutionEvent` | In source, unreleased | [`examples/autogen_support_agent/`](../examples/autogen_support_agent/) |
| `strands` | `mutiny-strands` | `StrandsAdapter` | AWS Strands Agents `Agent` | Message `toolUse` / `toolResult` content blocks | In source, unreleased | [`examples/strands_support_agent/`](../examples/strands_support_agent/) |
| `smolagents` | `mutiny-smolagents` | `SmolagentsAdapter` | ToolCallingAgent / local CodeAgent | Streamed tool events and local tool invocations | In source, unreleased | — |

| Adapter | Framework SDK | Extra / install note | Default execution |
|---|---|---|---|
| `openai-agents` | Required (`openai-agents`) | Bundled by `pip install mutiny-ai` | `Runner.run_sync` |
| `langgraph` | Optional | `pip install 'mutiny-langgraph[langgraph]'` or `langgraph` | `invoke`, else `ainvoke` |
| `crewai` | Optional | `pip install crewai` (no locked extra; CrewAI pins `openai<3`) | `Crew.kickoff` / `Agent.kickoff` |
| `http` | None (uses `httpx`) | Loopback hosts only unless `allow_non_loopback=True` | `POST /v1/chat/completions` |
| `pydantic-ai` | Required (`pydantic-ai-slim`) | Provider extras are separate | Sync agent run, `request_limit=10` |
| `anthropic` | Optional | `pip install 'mutiny-anthropic[anthropic]'` | Callable agent, or `client.messages.create` |
| `google-adk` | Optional | `pip install google-adk` | `runner.run`, else `run_async` |
| `mcp` | Optional | `pip install mcp` or `pip install 'mutiny-mcp[mcp]'` | Direct JSON dispatch, or `agent=` / `dispatcher=` |
| `llamaindex` | Optional | `pip install 'mutiny-llamaindex[llamaindex]'` | `agent.run(...)` |
| `autogen` | Optional | `pip install 'mutiny-autogen[autogen]'` or `pip install ag2` | `agent.on_messages(...)`, else `run` / `generate_reply` |
| `strands` | Optional | `pip install strands-agents` or `pip install 'mutiny-strands[strands]'` | `agent(prompt)`, else `invoke` |
| `smolagents` | Optional | `pip install -e 'packages/mutiny_smolagents[smolagents]'` | `agent.run(..., stream=True)` |

Unreleased packages are **not** on PyPI. Install them from a source checkout.
`mutiny init` scaffolds the OpenAI Agents stub by default. Pass
`--adapter NAME` to write a starter factory for another framework.

---

## Shared wiring

From a Mutiny checkout:

```bash
uv sync --group dev
```

In the agent project, keep this shape:

```python
# .mutiny/adapter.py
def create_adapter():
    ...
```

Then:

```bash
mutiny run
mutiny test
```

`mutiny run --hosted` still executes the adapter **locally** and uploads
redacted lineage. Edit `policy.yaml` so `tool` names match the tools your
adapter actually observes. See [`POLICY_CHEATSHEET.md`](./POLICY_CHEATSHEET.md).

---

## `openai-agents`

Shipped Adapter #1. `pip install mutiny-ai` is enough for a published install.

Source checkout:

```bash
pip install -e packages/mutiny_core -e packages/mutiny_openai_agents -e packages/mutiny_cli
```

```python
from agent import support_agent
from mutiny_openai_agents import OpenAIAgentsAdapter

def create_adapter():
    return OpenAIAgentsAdapter(
        agent=support_agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

`mutiny init` writes `agent_ref="module:attr"` instead of a live object.
Details: [`packages/mutiny_openai_agents`](../packages/mutiny_openai_agents/).

---

## `langgraph`

```bash
pip install -e packages/mutiny_core -e packages/mutiny_langgraph
pip install langgraph   # or: pip install 'mutiny-langgraph[langgraph]'
```

Duck-typed runnables work without LangGraph. A real compiled graph needs the
SDK; a missing install raises `ImportError` from `require_langgraph()`.

```python
from agent import support_graph
from mutiny_langgraph import LangGraphAdapter

def create_adapter():
    return LangGraphAdapter(
        support_graph,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Details: [`packages/mutiny_langgraph/README.md`](../packages/mutiny_langgraph/README.md).

---

## `crewai`

```bash
pip install -e packages/mutiny_core -e packages/mutiny_crewai
pip install crewai
```

Scripted CrewAI-shaped objects work without CrewAI. Pass exactly one of
`crew=` or `agent=`.

```python
from agent import support_crew
from mutiny_crewai import CrewAIAdapter

def create_adapter():
    return CrewAIAdapter(
        crew=support_crew,
        context={"customer": {"email": "alice@example.com"}},
    )
```

`Crew.kickoff` receives `inputs={"user_message": <turn>}` by default
(`input_key=` overrides the field). Details:
[`packages/mutiny_crewai/README.md`](../packages/mutiny_crewai/README.md).

---

## `http`

```bash
pip install -e packages/mutiny_core -e packages/mutiny_http
```

Default allowlist is `localhost`, `127.0.0.1`, and `::1`. Other hosts raise
`UnauthorizedTargetError` unless you pass `allow_non_loopback=True`.

```python
from mutiny_http import HttpTargetAdapter

def create_adapter():
    return HttpTargetAdapter(
        base_url="http://127.0.0.1:11434/v1",
        model="llama3.1",
        context={"customer": {"email": "alice@example.com"}},
    )
```

JSON tool-trace servers:

```python
HttpTargetAdapter(
    base_url="http://127.0.0.1:8765/v1",
    tool_trace_path="tool-trace",
)
```

`protocol="tool_trace"` skips chat completions. Details:
[`packages/mutiny_http/README.md`](../packages/mutiny_http/README.md).

---

## `pydantic-ai`

```bash
pip install -e packages/mutiny_core -e packages/mutiny_pydantic_ai
```

The package depends on `pydantic-ai-slim>=2.61.0,<3`. Install your provider
extra separately for live models.

```python
from agent import support_agent
from mutiny_pydantic_ai import PydanticAIAdapter

def create_adapter():
    return PydanticAIAdapter(
        support_agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Only validated, executed function-tool calls become evidence. Output-schema
tools, argument validation failures, skipped calls, and provider-side built-in
tools do not. Offline sample:
[`examples/pydantic_ai_agent/`](../examples/pydantic_ai_agent/). Details:
[`packages/mutiny_pydantic_ai/README.md`](../packages/mutiny_pydantic_ai/README.md).

---

## `anthropic`

```bash
pip install -e packages/mutiny_core -e "packages/mutiny_anthropic[anthropic]"
```

`anthropic` is optional for scripted agents. A live client needs the extra.

```python
from agent import support_agent
from mutiny_anthropic import AnthropicTargetAdapter

def create_adapter():
    return AnthropicTargetAdapter(
        agent=support_agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Pass `client=` instead of `agent=` to drive `messages.create` with `tools=`
and `tool_handlers=`. Details:
[`packages/mutiny_anthropic/README.md`](../packages/mutiny_anthropic/README.md).

---

## `google-adk`

```bash
pip install -e packages/mutiny_core -e packages/mutiny_google_adk
pip install google-adk
```

Pass exactly one of `runner=`, `agent=`, or `runner_factory=`. `agent=` wraps
the ADK agent in `InMemoryRunner` and requires `google-adk`.

```python
from agent import support_runner
from mutiny_google_adk import GoogleADKAdapter

def create_adapter():
    return GoogleADKAdapter(
        support_runner,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Partial streaming events are ignored. Details:
[`packages/mutiny_google_adk/README.md`](../packages/mutiny_google_adk/README.md).

---

## `mcp`

`mutiny-mcp` is unreleased and installable from this checkout. It is not
on PyPI.

```bash
pip install -e packages/mutiny_core -e packages/mutiny_mcp
pip install mcp   # optional: pip install 'mutiny-mcp[mcp]'
```

Duck-typed clients with `list_tools()` and `call_tool(name, arguments)`
work without the official SDK. Pass `server=`, `client=`, or `session=`.
Pass `agent=` to drive an MCP-backed agent; the adapter records every
intercepted tool call.

```python
from mutiny_mcp import McpTargetAdapter, MockMcpServer

def create_adapter():
    return McpTargetAdapter(
        server=MockMcpServer(),
        context={"customer": {"email": "alice@example.com"}},
    )
```

Direct tool-server turns accept JSON
`{"name": "<tool>", "arguments": {...}}`. Remote HTTP MCP URLs default to
loopback. Details:
[`packages/mutiny_mcp/README.md`](../packages/mutiny_mcp/README.md).

---

## `llamaindex`

`mutiny-llamaindex` is in source and not on PyPI yet. From a checkout:

```bash
pip install -e packages/mutiny_core -e packages/mutiny_llamaindex
pip install llama-index-core   # or: pip install 'mutiny-llamaindex[llamaindex]'
```

```python
from agent import support_agent
from mutiny_llamaindex import LlamaIndexAdapter

def create_adapter():
    return LlamaIndexAdapter(
        support_agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

The adapter streams `ToolCall` / `ToolCallResult` events when available, then
falls back to `AgentOutput.tool_calls` and chat `sources`. Offline sample:
[`examples/llamaindex_agent/`](../examples/llamaindex_agent/). Details:
[`packages/mutiny_llamaindex/README.md`](../packages/mutiny_llamaindex/README.md).

---

## `autogen`

`mutiny-autogen` targets Microsoft AutoGen (v0.4+) and AG2 agents. It is in
source and not on PyPI yet.

```bash
pip install -e packages/mutiny_core -e packages/mutiny_autogen
pip install 'mutiny-autogen[autogen]'   # or: pip install ag2
```

```python
from agent import support_agent
from mutiny_autogen import AutoGenAdapter

def create_adapter():
    return AutoGenAdapter(
        agent=support_agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

Tool evidence comes from wrapping tool objects (`run_json` / `run`) or
`function_map` callables, with `ToolCallRequestEvent` /
`ToolCallExecutionEvent` and OpenAI-style `tool_calls` as the fallback when
the agent exposes no tools. Details: [`packages/mutiny_autogen/README.md`](../packages/mutiny_autogen/README.md).

---

## `strands`

`mutiny-strands` is unreleased and installable from this checkout. It is not
on PyPI.

```bash
pip install -e packages/mutiny_core -e packages/mutiny_strands
pip install strands-agents   # optional: pip install 'mutiny-strands[strands]'
```

```python
from strands import Agent
from mutiny_strands import StrandsAdapter

agent = Agent(model=..., tools=[...])

def create_adapter():
    return StrandsAdapter(
        agent=agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

The adapter calls the agent and reads Strands message content blocks:
`toolUse` (name, id, JSON input), `toolResult` (id, status, content), and the
final assistant text. Scripted Strands-shaped agents work without the SDK.
Details: [`packages/mutiny_strands/README.md`](../packages/mutiny_strands/README.md).

---

## `smolagents`

The unreleased optional adapter supports local ToolCallingAgent and CodeAgent
with streamed step evidence and local CodeAgent tool invocation tracking.
Use `agent_factory=` for independent sessions, and see the
[package README](../packages/mutiny_smolagents/README.md) for installation and limitations.

## Choosing an adapter

- OpenAI Agents SDK project → `openai-agents`
- LangGraph compiled graph → `langgraph`
- CrewAI crew or agent → `crewai`
- Ollama / vLLM / LiteLLM / custom local HTTP → `http`
- PydanticAI `Agent` → `pydantic-ai`
- Anthropic tool-use or Claude-style callable → `anthropic`
- Google ADK runner → `google-adk`
- MCP tool server or MCP-backed agent → `mcp`
- LlamaIndex `FunctionAgent` or `ReActAgent` → `llamaindex`
- AutoGen v0.4 or AG2 agent → `autogen`
- AWS Strands Agents `Agent` → `strands`
- Hugging Face ToolCallingAgent or local CodeAgent → `smolagents`

Building a new adapter? Implement `TargetAdapter` in `packages/mutiny_core`
and keep framework SDK imports out of Core. See
[`ARCHITECTURE.md`](./ARCHITECTURE.md) and [`CONTRIBUTING.md`](../CONTRIBUTING.md).
