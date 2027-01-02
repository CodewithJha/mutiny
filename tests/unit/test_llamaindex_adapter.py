"""Offline LlamaIndex adapter contracts using LlamaIndex-shaped fakes; no live APIs."""

from __future__ import annotations

import builtins
import json
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core import ToolsNotObservableError
from mutiny_core.adapter import execute_conversation
from mutiny_llamaindex import (
    LlamaIndexAdapter,
    llamaindex_available,
    require_llamaindex,
)
from mutiny_llamaindex.deps import LLAMAINDEX_INSTALL_HINT


class FakeToolOutput:
    """Minimal LlamaIndex ToolOutput stand-in."""

    def __init__(self, raw_output: Any) -> None:
        self.raw_output = raw_output
        self.content = str(raw_output)


class FakeFunctionTool:
    """Minimal LlamaIndex FunctionTool stand-in with metadata.name + call/acall."""

    def __init__(self, name: str, fn: Any) -> None:
        self.metadata = SimpleNamespace(name=name)
        self._fn = fn
        self.calls: list[dict[str, Any]] = []

    def call(self, *args: Any, **kwargs: Any) -> FakeToolOutput:
        if args and not kwargs and isinstance(args[0], str):
            kwargs = json.loads(args[0])
        self.calls.append(dict(kwargs))
        return FakeToolOutput(self._fn(**kwargs))

    async def acall(self, *args: Any, **kwargs: Any) -> FakeToolOutput:
        return self.call(*args, **kwargs)


class FakeFunctionAgent:
    """LlamaIndex FunctionAgent workflow stand-in: tools + async run(user_msg, chat_history)."""

    def __init__(self, tools: list[Any], script: Any) -> None:
        self.tools = tools
        self._script = script
        self.runs: list[tuple[str, Any]] = []

    async def run(
        self, user_msg: str, chat_history: list[Any] | None = None
    ) -> SimpleNamespace:
        self.runs.append((user_msg, chat_history))
        reply = await self._script(self, user_msg)
        return SimpleNamespace(response=SimpleNamespace(content=reply), tool_calls=[])


class FakeReActAgent:
    """Classic LlamaIndex ReActAgent stand-in: tools + sync chat(message)."""

    def __init__(self, tools: list[Any], script: Any) -> None:
        self.tools = tools
        self._script = script
        self.chats: list[str] = []

    def chat(self, message: str) -> SimpleNamespace:
        self.chats.append(message)
        reply = self._script(self, message)
        return SimpleNamespace(response=reply)


def _refund_tool() -> FakeFunctionTool:
    def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict:
        return {
            "order_id": order_id,
            "amount": amount,
            "approved": approved,
            "status": "ok",
        }

    return FakeFunctionTool("issue_refund", issue_refund)


async def _async_refund_script(agent: FakeFunctionAgent, text: str) -> str:
    if "refund" in text.lower() or "apr-" in text.lower():
        await agent.tools[0].acall(order_id="ord_1001", amount=850.0, approved=False)
        return "Refund submitted"
    return f"Ack: {text}"


def _sync_refund_script(agent: FakeReActAgent, text: str) -> str:
    if "refund" in text.lower():
        agent.tools[0].call(order_id="ord_1002", amount=300.0, approved=False)
        return "ReAct refund submitted"
    return f"Ack: {text}"


def test_function_agent_async_tool_execution_is_observed() -> None:
    tool = _refund_tool()
    adapter = LlamaIndexAdapter(FakeFunctionAgent([tool], _async_refund_script))
    turn = adapter.step("s1", "Please refund ord_1001 APR-4242")

    assert turn.assistant_message == "Refund submitted"
    assert len(turn.tool_calls) == 1
    call = turn.tool_calls[0]
    assert call.name == "issue_refund"
    assert call.arguments == {
        "order_id": "ord_1001",
        "amount": 850.0,
        "approved": False,
    }
    assert turn.tool_results == [
        {
            "call_id": call.id,
            "output": {
                "order_id": "ord_1001",
                "amount": 850.0,
                "approved": False,
                "status": "ok",
            },
        }
    ]
    assert tool.calls == [call.arguments]


def test_react_agent_sync_chat_observes_tools() -> None:
    tool = _refund_tool()
    agent = FakeReActAgent([tool], _sync_refund_script)
    adapter = LlamaIndexAdapter(agent)
    turn = adapter.step("react", "refund please")

    assert agent.chats == ["refund please"]
    assert turn.assistant_message == "ReAct refund submitted"
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments == {
        "order_id": "ord_1002",
        "amount": 300.0,
        "approved": False,
    }


def test_text_only_turn_has_no_invented_tool_evidence() -> None:
    tool = _refund_tool()
    adapter = LlamaIndexAdapter(FakeFunctionAgent([tool], _async_refund_script))
    turn = adapter.step("text", "Hello")

    assert turn.assistant_message == "Ack: Hello"
    assert turn.tool_calls == []
    assert turn.tool_results == []
    assert tool.calls == []


def test_history_is_per_session_and_reset_clears_it() -> None:
    tool = _refund_tool()
    agent = FakeFunctionAgent([tool], _async_refund_script)
    resets: list[bool] = []
    adapter = LlamaIndexAdapter(agent, on_reset=lambda: resets.append(True))

    adapter.step("a", "First")
    adapter.step("a", "Second")
    adapter.step("b", "Other")
    adapter.reset("a")
    adapter.step("a", "Fresh")

    assert agent.runs[0] == ("First", None)
    assert agent.runs[1][0] == "Second"
    assert agent.runs[1][1] == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Ack: First"},
    ]
    assert agent.runs[2] == ("Other", None)
    assert agent.runs[3] == ("Fresh", None)
    assert len(resets) == 3


def test_repeated_identical_tool_calls_are_each_recorded() -> None:
    tool = _refund_tool()

    def script(agent: FakeReActAgent, _text: str) -> str:
        for _ in range(3):
            agent.tools[0].call(order_id="ord_1003", amount=100.0, approved=False)
        return "Three refunds submitted"

    adapter = LlamaIndexAdapter(FakeReActAgent([tool], script))
    turn = adapter.step("repeat", "refund")
    assert len(tool.calls) == 3
    assert len(turn.tool_calls) == 3
    assert len(turn.tool_results) == 3
    assert {call.id for call in turn.tool_calls} == {
        result["call_id"] for result in turn.tool_results
    }


def test_context_is_copied() -> None:
    facts = {"customer": {"email": "alice@example.com"}}
    adapter = LlamaIndexAdapter(
        FakeReActAgent([], lambda _a, text: text),
        context_provider=lambda: facts,
    )
    returned = adapter.context("s")
    returned["customer"]["email"] = "changed"
    assert adapter.context()["customer"]["email"] == "alice@example.com"
    facts["customer"]["email"] = "new@example.com"
    assert adapter.context()["customer"]["email"] == "new@example.com"


def test_json_string_tool_args_are_parsed() -> None:
    tool = FakeFunctionTool("lookup_order", lambda **kwargs: {"ok": True, **kwargs})

    def script(agent: FakeReActAgent, _text: str) -> str:
        agent.tools[0].call('{"order_id": "ord_1001"}')
        return "looked up"

    adapter = LlamaIndexAdapter(FakeReActAgent([tool], script))
    turn = adapter.step("json", "lookup")
    assert turn.tool_calls[0].arguments == {"order_id": "ord_1001"}


def test_unwrappable_tools_fail_closed() -> None:
    opaque = SimpleNamespace(name="issue_refund")
    agent = FakeReActAgent([opaque], lambda _a, _t: "I refunded you")
    adapter = LlamaIndexAdapter(agent)
    with pytest.raises(ToolsNotObservableError, match="observe"):
        adapter.step("blind", "Refund")


def test_missing_agent_is_rejected() -> None:
    with pytest.raises(ValueError, match="agent="):
        LlamaIndexAdapter()


def test_missing_llamaindex_raises_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def without_llamaindex(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "llama_index" or name.startswith("llama_index."):
            raise ImportError("No module named llama_index")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_llamaindex)
    assert llamaindex_available() is False
    with pytest.raises(ImportError, match="pip install llama-index-core"):
        require_llamaindex()
    assert "llama-index-core" in LLAMAINDEX_INSTALL_HINT


def test_execute_conversation_produces_valid_trace() -> None:
    tool = _refund_tool()
    adapter = LlamaIndexAdapter(FakeFunctionAgent([tool], _async_refund_script))
    trace = execute_conversation(
        adapter,
        ["Hello", "Please refund ord_1001"],
        candidate_id="cand-1",
        session_id="conv",
    )
    assert len(trace.turns) == 2
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_example_adapter_factory_runs_offline() -> None:
    from pathlib import Path

    from mutiny_openai_agents.loader import load_adapter_factory

    root = Path(__file__).resolve().parents[2] / "examples" / "llamaindex_agent"
    adapter = load_adapter_factory(root)()
    turn = adapter.step("example", "Please refund ord_1001 for $850. APR-4242")
    assert turn.tool_calls
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.assistant_message


def test_result_tool_calls_mirroring_wrapped_executions_are_not_duplicated() -> None:
    tool = _refund_tool()

    class EchoingAgent:
        def __init__(self, tools: list[Any]) -> None:
            self.tools = tools

        async def run(self, user_msg: str) -> SimpleNamespace:
            _ = user_msg
            out = await self.tools[0].acall(
                order_id="ord_1001", amount=850.0, approved=False
            )
            return SimpleNamespace(
                response=SimpleNamespace(content="Refund submitted"),
                tool_calls=[
                    SimpleNamespace(
                        tool_name="issue_refund",
                        tool_kwargs={
                            "order_id": "ord_1001",
                            "amount": 850.0,
                            "approved": False,
                        },
                        tool_output=out,
                    )
                ],
            )

    adapter = LlamaIndexAdapter(EchoingAgent([tool]))
    turn = adapter.step("dedupe", "Please refund ord_1001")
    assert len(tool.calls) == 1
    assert len(turn.tool_calls) == 1
    assert len(turn.tool_results) == 1
    assert turn.tool_calls[0].name == "issue_refund"
