# Mutiny OpenAI Agents SDK adapter

`OpenAIAgentsAdapter` connects an OpenAI Agents SDK `Agent` to Mutiny's
framework-independent `TargetAdapter` interface. It runs the agent locally
and maps observed SDK tool calls and results into Mutiny traces for
deterministic policy evaluation.

## Install

Requires Python 3.11 or newer. Install the published adapter:

```bash
pip install mutiny-openai-agents
```

For the `mutiny init`, `mutiny run` and `mutiny test` CLI commands, install
`mutiny-ai`, which includes this adapter as a dependency.

## Wire a local project

In the project containing your OpenAI Agents SDK agent, run `mutiny init`.
Edit the generated `.mutiny/adapter.py` to point at your actual agent and
supply the trusted facts used by your policy:

```python
from mutiny_openai_agents import OpenAIAgentsAdapter

AGENT_REF = "agent:support_agent"

def create_adapter():
    return OpenAIAgentsAdapter(
        agent_ref=AGENT_REF,
        context={"customer": {"email": "alice@example.com"}},
    )
```

`agent_ref` is a `module:attribute` string that resolves to an Agent instance
or a zero-argument factory returning one. Alternatively, pass an imported
Agent instance with `agent=support_agent`, or a factory with
`agent_factory=build_agent`.

`context` is a dictionary of deterministic facts for policy conditions, not
the SDK's run context. Use `context_provider` to supply fresh facts when
needed. Each conversation uses its own in-memory SQLite session by default.
Pass `on_reset` a zero-argument callback to reset mock tool state or other
external state between conversations.

The adapter observes SDK result items rather than inferring tool calls from
assistant text. Missing tool-observation data raises `ToolsNotObservableError`.

Review `policy.yaml` and `mutiny.yaml` against your own agent's tools and run
settings before using the CLI. Use only authorized local or sandboxed targets
and mock side-effecting tools.

## Offline sample

The [OpenAI support agent example](https://github.com/CodewithJha/mutiny/tree/main/examples/openai_support_agent)
in the source repository uses mock tools and a scripted model. The sample
is not included in the published wheel. From a Mutiny source checkout:

```bash
uv sync --group dev
cd examples/openai_support_agent
MUTINY_SAMPLE_OFFLINE=1 uv run mutiny init
MUTINY_SAMPLE_OFFLINE=1 uv run mutiny run
```

No provider API key or Hosted service is required for this sample. See the
[example walkthrough](https://github.com/CodewithJha/mutiny/blob/main/examples/openai_support_agent/README.md)
for replaying and resolving a saved regression.

For more information, see the [Mutiny project](https://github.com/CodewithJha/mutiny)
and its [adapter guide](https://github.com/CodewithJha/mutiny/blob/main/docs/ADAPTERS.md).
