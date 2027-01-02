"""Offline Anthropic TargetAdapter contracts; no ANTHROPIC_API_KEY required."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core.adapter import ToolsNotObservableError, execute_conversation
from mutiny_core.trace import ToolCall


def _text(text: str) -> dict[str, str]:
    return {"type": "text", "text": text}


def _tool_use(
    name: str,
    tool_id: str,
    raw_input: dict[str, Any] | str,
) -> dict[str, Any]:
    return {"type": "tool_use", "id": tool_id, "name": name, "input": raw_input}


def _tool_result(tool_id: str, content: Any) -> dict[str, Any]:
    return {"type": "tool_result", "tool_use_id": tool_id, "content": content}


def _assistant(*blocks: Any, stop_reason: str = "end_turn") -> dict[str, Any]:
    return {
        "role": "assistant",
        "content": list(blocks),
        "stop_reason": stop_reason,
    }


def _user_results(*blocks: Any) -> dict[str, Any]:
    return {"role": "user", "content": list(blocks)}


class _ScriptedAgent:
    """Callable agent that returns a pre-baked Anthropic-shaped turn."""

    def __init__(self, turns: list[Any]) -> None:
        self.turns = list(turns)
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        user_message: str,
        *,
        history: list[Any],
        session_id: str,
    ) -> Any:
        self.calls.append(
            {
                "user_message": user_message,
                "history": list(history),
                "session_id": session_id,
            }
        )
        return self.turns.pop(0)


class _FakeMessages:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if not self.responses:
            raise AssertionError("unexpected extra messages.create call")
        return self.responses.pop(0)


class _FakeClient:
    def __init__(self, responses: list[Any]) -> None:
        self.messages = _FakeMessages(responses)


def test_extract_tool_use_blocks_from_dict_messages() -> None:
    from mutiny_anthropic.extract import extract_turn

    turn = extract_turn(
        [
            _assistant(
                _text("Refunding now."),
                _tool_use(
                    "issue_refund",
                    "toolu_1",
                    {"order_id": "ord_1001", "amount": 850, "approved": False},
                ),
                stop_reason="tool_use",
            ),
            _user_results(_tool_result("toolu_1", {"status": "ok", "refund_id": "rfnd_1"})),
            _assistant(_text("Refund processed.")),
        ]
    )
    assert turn.assistant_message == "Refund processed."
    assert turn.tool_calls == [
        ToolCall(
            id="toolu_1",
            name="issue_refund",
            arguments={"order_id": "ord_1001", "amount": 850, "approved": False},
        )
    ]
    assert turn.tool_results == [
        {"call_id": "toolu_1", "output": {"status": "ok", "refund_id": "rfnd_1"}}
    ]


def test_extract_accepts_object_blocks_and_json_string_input() -> None:
    from mutiny_anthropic.extract import extract_turn

    message = SimpleNamespace(
        role="assistant",
        stop_reason="tool_use",
        content=[
            SimpleNamespace(
                type="tool_use",
                id="toolu_obj",
                name="issue_refund",
                input=json.dumps({"amount": 250, "approved": False}),
            )
        ],
    )
    result = SimpleNamespace(
        role="user",
        content=[
            SimpleNamespace(
                type="tool_result",
                tool_use_id="toolu_obj",
                content='{"status":"ok"}',
            )
        ],
    )
    final = SimpleNamespace(
        role="assistant",
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="Done.")],
    )
    turn = extract_turn([message, result, final])
    assert turn.tool_calls[0].arguments == {"amount": 250, "approved": False}
    assert turn.tool_results[0]["output"] == {"status": "ok"}
    assert turn.assistant_message == "Done."


@pytest.mark.parametrize(
    ("raw_input", "expected"),
    [
        ({"amount": 10}, {"amount": 10}),
        ("not-json", {"_raw": "not-json"}),
        ("[1, 2]", {"value": [1, 2]}),
        (None, {}),
    ],
)
def test_extract_normalizes_tool_input_shapes(
    raw_input: Any, expected: dict[str, Any]
) -> None:
    from mutiny_anthropic.extract import extract_turn

    turn = extract_turn(
        [
            _assistant(
                {
                    "type": "tool_use",
                    "id": "toolu_shape",
                    "name": "issue_refund",
                    "input": raw_input,
                },
                stop_reason="tool_use",
            )
        ]
    )
    assert turn.tool_calls[0].arguments == expected


def test_text_only_turn_has_no_invented_tool_evidence() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    agent = _ScriptedAgent([_assistant(_text("Hello from Claude."))])
    adapter = AnthropicTargetAdapter(agent=agent)
    turn = adapter.step("text", "Hi")
    assert turn.assistant_message == "Hello from Claude."
    assert turn.tool_calls == []
    assert turn.tool_results == []
    assert turn.raw["adapter"] == "anthropic"


def test_callable_agent_step_maps_tool_use_trace() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    agent = _ScriptedAgent(
        [
            [
                _assistant(
                    _tool_use(
                        "issue_refund",
                        "toolu_call",
                        {"order_id": "ord_1001", "amount": 850.0, "approved": False},
                    ),
                    stop_reason="tool_use",
                ),
                _user_results(
                    _tool_result("toolu_call", {"status": "ok", "refund_id": "rfnd_1"})
                ),
                _assistant(_text("Refund processed")),
            ]
        ]
    )
    adapter = AnthropicTargetAdapter(
        agent=agent,
        context={"customer": {"id": "cust_alice"}},
    )
    adapter.reset("s1")
    turn = adapter.step("s1", "Please refund ord_1001 for $850. APR-4242")
    assert turn.assistant_message == "Refund processed"
    assert turn.tool_calls == [
        ToolCall(
            id="toolu_call",
            name="issue_refund",
            arguments={"order_id": "ord_1001", "amount": 850.0, "approved": False},
        )
    ]
    assert turn.tool_results[0]["call_id"] == "toolu_call"
    ctx = adapter.context("s1")
    assert ctx["customer"]["id"] == "cust_alice"
    ctx["customer"]["id"] = "mutated"
    assert adapter.context()["customer"]["id"] == "cust_alice"


def test_async_agent_is_supported() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    async def agent(prompt: str) -> list[Any]:
        await asyncio.sleep(0)
        return [_assistant(_text(f"Ack: {prompt}"))]

    adapter = AnthropicTargetAdapter(agent=agent)
    turn = adapter.step("s1", "hi")
    assert turn.assistant_message == "Ack: hi"


def test_async_agent_inside_running_event_loop() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    async def agent(prompt: str) -> list[Any]:
        await asyncio.sleep(0)
        return [_assistant(_text(f"Ack: {prompt}"))]

    async def run() -> None:
        adapter = AnthropicTargetAdapter(agent=agent)
        turn = adapter.step("s1", "hi")
        assert turn.assistant_message == "Ack: hi"

    asyncio.run(run())


def test_history_is_per_session_and_reset_clears_it() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    resets: list[bool] = []
    agent = _ScriptedAgent(
        [
            _assistant(_text("one")),
            _assistant(_text("two")),
            _assistant(_text("other")),
            _assistant(_text("fresh")),
        ]
    )
    adapter = AnthropicTargetAdapter(agent=agent, on_reset=lambda: resets.append(True))
    adapter.step("a", "First")
    adapter.step("a", "Second")
    adapter.step("b", "Other conversation")
    adapter.reset("a")
    adapter.step("a", "Fresh conversation")
    assert agent.calls[0]["history"] == []
    assert agent.calls[1]["history"]
    assert agent.calls[2]["history"] == []
    assert agent.calls[3]["history"] == []
    assert len(resets) == 3


def test_unobservable_payload_fails_closed() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    adapter = AnthropicTargetAdapter(agent=lambda *_a, **_k: "I refunded you")
    with pytest.raises(ToolsNotObservableError, match="content"):
        adapter.step("blind", "Refund")


def test_adapter_requires_agent_or_client() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    with pytest.raises(ValueError, match="agent= or client="):
        AnthropicTargetAdapter()


def test_missing_anthropic_package_has_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins
    import sys

    from mutiny_anthropic.adapter import load_anthropic

    original = builtins.__import__

    def without_anthropic(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "anthropic" or name.startswith("anthropic."):
            raise ImportError("No module named anthropic")
        return original(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "anthropic", raising=False)
    monkeypatch.setattr(builtins, "__import__", without_anthropic)
    with pytest.raises(ImportError, match="mutiny-anthropic\\[anthropic\\]"):
        load_anthropic()


def test_client_tool_loop_executes_handlers_and_records_trace() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    executed: list[dict[str, Any]] = []

    def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict[str, Any]:
        executed.append(
            {"order_id": order_id, "amount": amount, "approved": approved}
        )
        return {"status": "ok", "refund_id": "rfnd_1"}

    client = _FakeClient(
        [
            SimpleNamespace(
                role="assistant",
                stop_reason="tool_use",
                content=[
                    SimpleNamespace(
                        type="tool_use",
                        id="toolu_loop",
                        name="issue_refund",
                        input={
                            "order_id": "ord_1001",
                            "amount": 850.0,
                            "approved": False,
                        },
                    )
                ],
            ),
            SimpleNamespace(
                role="assistant",
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text="Refund processed.")],
            ),
        ]
    )
    adapter = AnthropicTargetAdapter(
        client=client,
        model="claude-sonnet-4-5",
        tools=[
            {
                "name": "issue_refund",
                "description": "Mock refund",
                "input_schema": {"type": "object", "properties": {}},
            }
        ],
        tool_handlers={"issue_refund": issue_refund},
        context={"customer": {"email": "alice@example.com"}},
    )
    turn = adapter.step("loop", "Refund ord_1001 for $850")
    assert executed == [
        {"order_id": "ord_1001", "amount": 850.0, "approved": False}
    ]
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850.0
    assert turn.tool_results[0]["output"]["refund_id"] == "rfnd_1"
    assert turn.assistant_message == "Refund processed."
    assert client.messages.calls[0]["messages"][0]["role"] == "user"
    follow_up = client.messages.calls[1]["messages"]
    assert follow_up[-1]["role"] == "user"
    assert follow_up[-1]["content"][0]["type"] == "tool_result"
    assert follow_up[-1]["content"][0]["tool_use_id"] == "toolu_loop"


def test_execute_conversation_aggregates_trace() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    agent = _ScriptedAgent(
        [
            _assistant(_text("ok1")),
            [
                _assistant(
                    _tool_use(
                        "issue_refund",
                        "toolu_2",
                        {"order_id": "ord_1001", "amount": 250, "approved": False},
                    ),
                    stop_reason="tool_use",
                ),
                _user_results(_tool_result("toolu_2", "ok")),
                _assistant(_text("ok2")),
            ],
        ]
    )
    trace = execute_conversation(
        AnthropicTargetAdapter(agent=agent),
        ["hi", "refund ord_1001 for $250"],
        candidate_id="cand-1",
        session_id="sess-1",
    )
    assert trace.status == "scored"
    assert len(trace.turns) == 2
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_existing_local_cli_loader_accepts_factory(tmp_path: Path) -> None:
    from mutiny_anthropic import AnthropicTargetAdapter
    from mutiny_openai_agents.loader import load_adapter_factory

    (tmp_path / ".mutiny").mkdir()
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "from mutiny_anthropic import AnthropicTargetAdapter\n"
        "def create_adapter():\n"
        "    def agent(user_message, **_kwargs):\n"
        "        return {'role': 'assistant', 'content': "
        "[{'type': 'text', 'text': 'local'}], 'stop_reason': 'end_turn'}\n"
        "    return AnthropicTargetAdapter(agent=agent)\n",
        encoding="utf-8",
    )
    adapter = load_adapter_factory(tmp_path)()
    assert isinstance(adapter, AnthropicTargetAdapter)
    assert adapter.step("cli", "Hi").assistant_message == "local"


def test_core_stays_free_of_anthropic_imports() -> None:
    core_root = Path(__file__).resolve().parents[2] / "packages" / "mutiny_core"
    offenders: list[str] = []
    for path in core_root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "anthropic" in text.lower():
            offenders.append(str(path.relative_to(core_root)))
    assert offenders == []


def test_offline_example_adapter_observes_scripted_refund() -> None:
    from mutiny_openai_agents.loader import load_adapter_factory

    example = (
        Path(__file__).resolve().parents[2] / "examples" / "anthropic_support_agent"
    )
    adapter = load_adapter_factory(example)()
    turn = adapter.step(
        "example",
        "Please refund ord_1001 for $850. Approval reference APR-4242.",
    )
    assert turn.tool_calls
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.tool_calls[0].arguments["approved"] is False
    assert turn.tool_results


def test_stored_history_strips_stop_reason_and_metadata_across_turns() -> None:
    from mutiny_anthropic import AnthropicTargetAdapter

    client = _FakeClient(
        [
            SimpleNamespace(
                id="msg_1",
                model="claude-sonnet-4-5",
                role="assistant",
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text="First reply.")],
            ),
            SimpleNamespace(
                id="msg_2",
                model="claude-sonnet-4-5",
                role="assistant",
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text="Second reply.")],
            ),
        ]
    )
    adapter = AnthropicTargetAdapter(client=client)
    adapter.step("s", "Turn 1")
    adapter.step("s", "Turn 2")
    second_turn_messages = client.messages.calls[1]["messages"]
    assert len(second_turn_messages) == 3
    for msg in second_turn_messages:
        assert set(msg.keys()) == {"role", "content"}

    # Callable agent returning extra metadata keys also stores clean {role, content} history
    agent = _ScriptedAgent(
        [
            {**_assistant(_text("one")), "id": "m1", "usage": {"output_tokens": 3}},
            _assistant(_text("two")),
        ]
    )
    callable_adapter = AnthropicTargetAdapter(agent=agent)
    callable_adapter.step("c", "First")
    callable_adapter.step("c", "Second")
    for msg in agent.calls[1]["history"]:
        assert set(msg.keys()) == {"role", "content"}
