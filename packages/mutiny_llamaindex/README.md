# mutiny-llamaindex

Mutiny `TargetAdapter` for local LlamaIndex `FunctionAgent` and `ReActAgent`
workflows.

## Install

This package is in source and not published on PyPI yet. Install it from a
source checkout of this repository:

```bash
uv sync --group dev
```

`llama-index-core` is optional and only needed to run real LlamaIndex agents:

```bash
uv pip install llama-index-core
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
