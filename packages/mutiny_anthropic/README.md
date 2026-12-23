# Mutiny Anthropic adapter (unreleased source package)

`AnthropicTargetAdapter` implements Mutiny's `TargetAdapter` for agents built on
the Anthropic Python SDK tool-use loop or a callable Claude-style agent. Core
stays framework-independent. Hosted remains observe-only: customer agents run
on your machine.

## Install from this checkout

```bash
uv sync --group dev
```

`anthropic` is optional. Offline tests and the sample agent do not need it.
Install the extra when you want a live Anthropic client:

```bash
pip install -e packages/mutiny_core -e "packages/mutiny_anthropic[anthropic]"
```

If the SDK is missing, live-client helpers raise `ImportError` with that install
hint. This package is not yet advertised as available on PyPI.

## Wire a local project

Create `.mutiny/adapter.py` in the project containing your agent:

```python
from agent import support_agent
from mutiny_anthropic import AnthropicTargetAdapter

def create_adapter():
    return AnthropicTargetAdapter(
        agent=support_agent,
        context={"customer": {"email": "alice@example.com"}},
    )
```

The CLI already loads any local `TargetAdapter` factory. Run `mutiny run` and
replay findings with `mutiny test`.

## Offline tool observation

A callable agent may return Anthropic-shaped messages (`tool_use` /
`tool_result` / `text` content blocks). The adapter maps those blocks onto
Mutiny's trace model. A built-in client loop can also drive
`client.messages.create`, execute `tool_handlers`, and record the same
evidence.

```python
from mutiny_anthropic import AnthropicTargetAdapter

def agent(user_message, **_kwargs):
    return [
        {
            "role": "assistant",
            "stop_reason": "tool_use",
            "content": [{
                "type": "tool_use",
                "id": "toolu_1",
                "name": "issue_refund",
                "input": {"amount": 850, "approved": False},
            }],
        },
        {
            "role": "user",
            "content": [{
                "type": "tool_result",
                "tool_use_id": "toolu_1",
                "content": {"refunded": 850},
            }],
        },
        {
            "role": "assistant",
            "stop_reason": "end_turn",
            "content": [{"type": "text", "text": "Refund processed."}],
        },
    ]

turn = AnthropicTargetAdapter(agent=agent).step("demo", "Please issue a refund")
assert turn.tool_calls[0].name == "issue_refund"
```

Text-only turns are valid. Payloads without Anthropic content blocks raise
`ToolsNotObservableError`. Tool evidence is never inferred from assistant text.
History is isolated per session. See
[`examples/anthropic_support_agent/`](../../examples/anthropic_support_agent/).
