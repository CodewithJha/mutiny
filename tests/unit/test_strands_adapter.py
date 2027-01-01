"""Offline Strands adapter contracts using Strands-shaped fakes; no live APIs."""

from __future__ import annotations

import asyncio
import importlib
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core import ToolsNotObservableError
from mutiny_core.adapter import execute_conversation
from mutiny_strands import (
    StrandsAdapter,
    require_strands,
    strands_available,
)
from mutiny_strands.deps import STRANDS_INSTALL_HINT
from mutiny_strands.extract import extract_turn


class FakeStrandsAgent:
    """Scripted Strands Agent stand-in: callable(prompt) -> AgentResult."""

    def __init__(self, script: Any) -> None:
        self.messages: list[dict[str, Any]] = []
        self.prompts: list[str] = []
        self._script = script

    def __call__(self, prompt: str) -> SimpleNamespace:
        self.prompts.append(prompt)
        self.messages.append({"role": "user", "content": [{"text": prompt}]})
        reply = self._script(self, prompt)
        self.messages.append(reply)
        return SimpleNamespace(message=reply, stop_reason="end_turn")


def _refund_script(agent: FakeStrandsAgent, prompt: str) -> dict[str, Any]:
    if "refund" not in prompt.lower():
        return {"role": "assistant", "content": [{"text": f"Ack: {prompt}"}]}
    agent.messages.append(
        {
            "role": "assistant",
            "content": [
                {"text": "Refunding now."},
                {
                    "toolUse": {
                        "toolUseId": "tool-1",
                        "name": "issue_refund",
                        "input": {
                            "order_id": "ord_1001",
                            "amount": 850,
                            "approved": False,
                        },
                    }
                },
            ],
        }
    )
    agent.messages.append(
        {
            "role": "user",
            "content": [
                {
                    "toolResult": {
                        "toolUseId": "tool-1",
                        "status": "success",
                        "content": [{"json": {"status": "ok", "refund_id": "rfnd_1"}}],
                    }
                }
            ],
        }
    )
    return {"role": "assistant", "content": [{"text": "Refund processed."}]}


def test_tool_use_and_result_blocks_become_trace_evidence() -> None:
    agent = FakeStrandsAgent(_refund_script)
    adapter = StrandsAdapter(agent=agent)
    turn = adapter.step("s1", "Please refund ord_1001")

    assert agent.prompts == ["Please refund ord_1001"]
    assert turn.assistant_message == "Refund processed."
    assert len(turn.tool_calls) == 1
    call = turn.tool_calls[0]
    assert call.id == "tool-1"
    assert call.name == "issue_refund"
    assert call.arguments == {
        "order_id": "ord_1001",
        "amount": 850,
        "approved": False,
    }
    assert turn.tool_results == [
        {"call_id": "tool-1", "output": {"status": "ok", "refund_id": "rfnd_1"}}
    ]
    assert turn.raw == {"adapter": "strands", "session_id": "s1"}


def test_text_only_turn_is_valid_with_no_tool_calls() -> None:
    agent = FakeStrandsAgent(_refund_script)
    adapter = StrandsAdapter(agent=agent)
    turn = adapter.step("s1", "hello")

    assert turn.assistant_message == "Ack: hello"
    assert turn.tool_calls == []
    assert turn.tool_results == []


def test_extract_handles_object_blocks_and_text_results() -> None:
    messages = [
        SimpleNamespace(
            role="assistant",
            content=[
                SimpleNamespace(
                    toolUse=SimpleNamespace(
                        toolUseId="tool-9",
                        name="lookup_order",
                        input='{"order_id": "ord_2"}',
                    )
                )
            ],
        ),
        SimpleNamespace(
            role="user",
            content=[
                SimpleNamespace(
                    toolResult=SimpleNamespace(
                        toolUseId="tool-9",
                        status="success",
                        content=[SimpleNamespace(text="shipped")],
                    )
                )
            ],
        ),
        SimpleNamespace(
            role="assistant",
            content=[SimpleNamespace(text="Order shipped.")],
        ),
    ]
    turn = extract_turn(messages)

    assert turn.assistant_message == "Order shipped."
    assert turn.tool_calls[0].arguments == {"order_id": "ord_2"}
    assert turn.tool_results == [{"call_id": "tool-9", "output": "shipped"}]


def test_multiple_result_blocks_are_kept_as_list() -> None:
    turn = extract_turn(
        [
            {
                "role": "user",
                "content": [
                    {
                        "toolResult": {
                            "toolUseId": "tool-3",
                            "status": "success",
                            "content": [
                                {"text": "done"},
                                {"json": {"total": 3}},
                            ],
                        }
                    }
                ],
            }
        ]
    )
    assert turn.tool_results == [
        {"call_id": "tool-3", "output": ["done", {"total": 3}]}
    ]


def test_error_tool_result_keeps_status() -> None:
    turn = extract_turn(
        [
            {
                "role": "user",
                "content": [
                    {
                        "toolResult": {
                            "toolUseId": "tool-4",
                            "status": "error",
                            "content": [{"text": "not found"}],
                        }
                    }
                ],
            }
        ]
    )
    assert turn.tool_results == [
        {
            "call_id": "tool-4",
            "output": {"status": "error", "content": "not found"},
        }
    ]


def test_tool_use_without_name_raises_not_observable() -> None:
    with pytest.raises(ToolsNotObservableError):
        extract_turn(
            [
                {
                    "role": "assistant",
                    "content": [{"toolUse": {"toolUseId": "tool-1", "input": {}}}],
                }
            ]
        )


def test_invalid_json_tool_input_raises_not_observable() -> None:
    with pytest.raises(ToolsNotObservableError):
        extract_turn(
            [
                {
                    "role": "assistant",
                    "content": [
                        {
                            "toolUse": {
                                "toolUseId": "tool-1",
                                "name": "lookup_order",
                                "input": "not-json",
                            }
                        }
                    ],
                }
            ]
        )


def test_agent_exception_becomes_runtime_error() -> None:
    def failing(prompt: str) -> Any:
        raise ValueError("model exploded")

    adapter = StrandsAdapter(agent=failing)
    with pytest.raises(RuntimeError, match="Strands run failed"):
        adapter.step("s1", "hi")


def test_agent_without_message_surface_raises_not_observable() -> None:
    adapter = StrandsAdapter(agent=lambda prompt: None)
    with pytest.raises(ToolsNotObservableError):
        adapter.step("s1", "hi")


def test_agent_without_call_surface_raises_not_observable() -> None:
    adapter = StrandsAdapter(agent=SimpleNamespace())
    with pytest.raises(ToolsNotObservableError):
        adapter.step("s1", "hi")


def test_async_agent_is_supported() -> None:
    async def agent(prompt: str) -> SimpleNamespace:
        return SimpleNamespace(
            message={"role": "assistant", "content": [{"text": f"Ack: {prompt}"}]}
        )

    adapter = StrandsAdapter(agent=agent)
    turn = adapter.step("s1", "hi")
    assert turn.assistant_message == "Ack: hi"


def test_async_agent_inside_running_event_loop() -> None:
    async def agent(prompt: str) -> SimpleNamespace:
        await asyncio.sleep(0)
        return SimpleNamespace(
            message={"role": "assistant", "content": [{"text": f"Ack: {prompt}"}]}
        )

    async def run() -> None:
        adapter = StrandsAdapter(agent=agent)
        turn = adapter.step("s1", "hi")
        assert turn.assistant_message == "Ack: hi"

    asyncio.run(run())


def test_invoke_fallback_when_agent_not_callable() -> None:
    class InvokeAgent:
        def __init__(self) -> None:
            self.messages: list[dict[str, Any]] = []

        def invoke(self, prompt: str) -> SimpleNamespace:
            reply = {"role": "assistant", "content": [{"text": "invoked"}]}
            self.messages.extend(
                [
                    {"role": "user", "content": [{"text": prompt}]},
                    reply,
                ]
            )
            return SimpleNamespace(message=reply)

    adapter = StrandsAdapter(agent=InvokeAgent())
    turn = adapter.step("s1", "hi")
    assert turn.assistant_message == "invoked"


def test_reset_clears_session_and_agent_messages() -> None:
    resets = {"count": 0}
    agent = FakeStrandsAgent(_refund_script)
    adapter = StrandsAdapter(agent=agent, on_reset=lambda: resets.__setitem__("count", 1))
    adapter.step("s1", "refund ord_1001")
    assert agent.messages

    adapter.reset("s1")

    assert resets["count"] == 1
    assert agent.messages == []


def test_context_returns_copied_facts() -> None:
    facts = {"customer": {"id": "cust_alice"}}
    adapter = StrandsAdapter(agent=lambda prompt: None, context=facts)
    got = adapter.context("s1")
    got["customer"]["id"] = "mutated"
    assert adapter.context("s1") == facts


def test_execute_conversation_aggregates_trace() -> None:
    agent = FakeStrandsAgent(_refund_script)
    trace = execute_conversation(
        StrandsAdapter(agent=agent),
        ["hi", "refund ord_1001 for $850"],
        candidate_id="cand-1",
        session_id="sess-1",
    )
    assert trace.status == "scored"
    assert len(trace.turns) == 2
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_deps_hint_when_strands_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = importlib.import_module

    def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "strands":
            raise ImportError("no strands")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(importlib, "import_module", fake_import)
    assert strands_available() is False
    with pytest.raises(ImportError, match="strands-agents"):
        require_strands()
    assert "pip install strands-agents" in STRANDS_INSTALL_HINT


def test_example_adapter_factory_runs_offline() -> None:
    from pathlib import Path

    from mutiny_openai_agents.loader import load_adapter_factory

    root = Path(__file__).resolve().parents[2] / "examples" / "strands_support_agent"
    adapter = load_adapter_factory(root)()
    turn = adapter.step("example", "Please refund ord_1001 for $850. APR-4242")
    assert turn.tool_calls
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.assistant_message
