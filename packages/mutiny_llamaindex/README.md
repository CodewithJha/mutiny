# mutiny-llamaindex

Mutiny `TargetAdapter` for local LlamaIndex `FunctionAgent` and `ReActAgent`
workflows.

## Install

```bash
pip install mutiny-llamaindex llama-index-core
```

From source in this workspace:

```bash
uv sync --group dev
```

## Usage

```python
from llama_index.core.agent.workflow import FunctionAgent
from mutiny_llamaindex import LlamaIndexAdapter

agent = FunctionAgent(tools=[...], llm=...)
adapter = LlamaIndexAdapter(agent)
```

`LlamaIndexAdapter` wraps the agent's tools to capture every tool name, JSON
arguments, and tool output into Mutiny's trace schema without modifying
`mutiny_core`.
