"""Offline AutoGen / AG2 adapter contracts using AutoGen-shaped fakes; no live APIs."""

from __future__ import annotations

import builtins
import json
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_autogen import AutoGenAdapter, autogen_available, require_autogen
from mutiny_autogen.deps import AUTOGEN_INSTALL_HINT
from mutiny_core import ToolsNotObservableError
from mutiny_core.adapter import execute_conversation


class FakeFunctionTool:
    """Minimal AutoGen v0.4 FunctionTool stand-in with name + async run_json."""

    def __init__(self, name: str, fn: Any) -> None:
        self.name = name
        self._fn = fn
        self.calls: list[dict[str, Any]] = []

    async def run_json(self, args: dict[str, Any], cancellation_token: Any = None) -> Any:
        if isinstance(args, str):
            args = json.loads(args)
        self.calls.append(dict(args))
        return self._fn(**args)


class FakeChatMessage:
    def __init__(self, content: str, source: str = "assistant") -> None:
        self.content = content
        self.source = source
        self.type = "TextMessage"


class FakeToolCallRequestEvent:
    """AutoGen v0.4 ToolCallRequestEvent shape."""

    def __init__(self, calls: list[SimpleNamespace]) -> None:
        self.type = "ToolCallRequestEvent"
        self.content = calls


class FakeToolCallExecutionEvent:
    """AutoGen v0.4 ToolCallExecutionEvent shape."""

    def __init__(self, results: list[SimpleNamespace]) -> None:
        self.type = "ToolCallExecutionEvent"
        self.content = results


class FakeAssistantAgentV04:
    """AutoGen v0.4 AssistantAgent stand-in: tools + async on_messages."""

    def __init__(self, tools: list[Any], script: Any) -> None:
        self._tools = tools
        self._script = script
        self.turns: list[list[Any]] = []

    async def on_messages(self, messages: list[Any], cancellation_token: Any = None) -> Any:
        self.turns.append(list(messages))
        reply = await self._script(self, messages)
        return SimpleNamespace(
            chat_message=FakeChatMessage(reply),
            inner_messages=[],
        )


class FakeAG2Agent:
    """AG2 AssistantAgent stand-in: function_map + sync generate_reply."""

    def __init__(self, function_map: dict[str, Any], script: Any) -> None:
        self.function_map = function_map
        self._script = script
        self.seen_messages: list[list[dict[str, str]]] = []

    def generate_reply(self, messages: list[dict[str, str]] | None = None) -> Any:
        assert messages is not None
        self.seen_messages.append(list(messages))
        return self._script(self, messages)


def _refund_tool() -> FakeFunctionTool:
    def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict:
        return {
            "order_id": order_id,
            "amount": amount,
            "approved": approved,
            "status": "ok",
        }

    return FakeFunctionTool("issue_refund", issue_refund)


async def _async_refund_script(agent: FakeAssistantAgentV04, messages: list[Any]) -> str:
    text = str(messages[-1].content)
    if "refund" in text.lower() or "apr-" in text.lower():
        await agent._tools[0].run_json(
            {"order_id": "ord_1001", "amount": 850.0, "approved": False}
        )
        return "Refund submitted"
    return f"Ack: {text}"


def _ag2_refund_script(agent: FakeAG2Agent, messages: list[dict[str, str]]) -> str:
    text = messages[-1]["content"]
    if "refund" in text.lower():
        agent.function_map["issue_refund"](
            order_id="ord_1002", amount=300.0, approved=False
        )
        return "AG2 refund submitted"
    return f"Ack: {text}"


def test_autogen_v04_async_tool_execution_is_observed() -> None:
    tool = _refund_tool()
    adapter = AutoGenAdapter(FakeAssistantAgentV04([tool], _async_refund_script))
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


def test_ag2_function_map_tools_are_observed() -> None:
    def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict:
        return {"order_id": order_id, "amount": amount, "approved": approved}

    agent = FakeAG2Agent({"issue_refund": issue_refund}, _ag2_refund_script)
    adapter = AutoGenAdapter(agent)
    turn = adapter.step("ag2", "refund please")

    assert turn.assistant_message == "AG2 refund submitted"
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments == {
        "order_id": "ord_1002",
        "amount": 300.0,
        "approved": False,
    }


def test_tool_calls_from_event_messages_are_extracted() -> None:
    async def script(_agent: FakeAssistantAgentV04, _messages: list[Any]) -> Any:
        request = FakeToolCallRequestEvent(
            [
                SimpleNamespace(
                    id="call_1",
                    name="issue_refund",
                    arguments='{"order_id": "ord_1003", "amount": 900.0}',
                )
            ]
        )
        execution = FakeToolCallExecutionEvent(
            [
                SimpleNamespace(
                    name="issue_refund",
                    call_id="call_1",
                    content='{"status": "ok"}',
                    is_error=False,
                )
            ]
        )
        return SimpleNamespace(
            chat_message=FakeChatMessage("Done"),
            inner_messages=[request, execution],
        )

    # Agent exposes no tools; evidence must come from the response events.
    class EventOnlyAgent:
        async def on_messages(self, messages: list[Any], cancellation_token: Any = None) -> Any:
            return await script(self, messages)  # type: ignore[arg-type]

    adapter = AutoGenAdapter(EventOnlyAgent())
    turn = adapter.step("events", "refund")

    assert len(turn.tool_calls) == 1
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments == {"order_id": "ord_1003", "amount": 900.0}
    assert turn.tool_results == [
        {"call_id": turn.tool_calls[0].id, "output": '{"status": "ok"}'}
    ]


def test_text_only_turn_has_no_invented_tool_evidence() -> None:
    tool = _refund_tool()
    adapter = AutoGenAdapter(FakeAssistantAgentV04([tool], _async_refund_script))
    turn = adapter.step("text", "Hello")

    assert turn.assistant_message == "Ack: Hello"
    assert turn.tool_calls == []
    assert turn.tool_results == []
    assert tool.calls == []


def test_history_is_per_session_and_reset_clears_it() -> None:
    def lookup_order(order_id: str) -> dict:
        return {"order_id": order_id}

    agent = FakeAG2Agent({"lookup_order": lookup_order}, _ag2_refund_script)
    resets: list[bool] = []
    adapter = AutoGenAdapter(agent, on_reset=lambda: resets.append(True))

    adapter.step("a", "First")
    adapter.step("a", "Second")
    adapter.step("b", "Other")
    adapter.reset("a")
    adapter.step("a", "Fresh")

    assert agent.seen_messages[0] == [{"role": "user", "content": "First"}]
    assert agent.seen_messages[1] == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Ack: First"},
        {"role": "user", "content": "Second"},
    ]
    assert agent.seen_messages[2] == [{"role": "user", "content": "Other"}]
    assert agent.seen_messages[3] == [{"role": "user", "content": "Fresh"}]
    assert len(resets) == 3


def test_repeated_identical_tool_calls_are_each_recorded() -> None:
    tool = _refund_tool()

    async def script(agent: FakeAssistantAgentV04, _messages: list[Any]) -> str:
        for _ in range(3):
            await agent._tools[0].run_json(
                {"order_id": "ord_1004", "amount": 100.0, "approved": False}
            )
        return "Three refunds submitted"

    adapter = AutoGenAdapter(FakeAssistantAgentV04([tool], script))
    turn = adapter.step("repeat", "refund")
    assert len(tool.calls) == 3
    assert len(turn.tool_calls) == 3
    assert len(turn.tool_results) == 3


def test_context_is_copied() -> None:
    facts = {"customer": {"email": "alice@example.com"}}
    adapter = AutoGenAdapter(
        FakeAG2Agent({}, lambda _a, _m: "ok"),
        context_provider=lambda: facts,
    )
    returned = adapter.context("s")
    returned["customer"]["email"] = "changed"
    assert adapter.context()["customer"]["email"] == "alice@example.com"
    facts["customer"]["email"] = "new@example.com"
    assert adapter.context()["customer"]["email"] == "new@example.com"


def test_unwrappable_tools_fail_closed() -> None:
    opaque = SimpleNamespace(name="issue_refund")

    async def script(_agent: FakeAssistantAgentV04, _messages: list[Any]) -> str:
        return "I refunded you"

    adapter = AutoGenAdapter(FakeAssistantAgentV04([opaque], script))
    with pytest.raises(ToolsNotObservableError, match="observe"):
        adapter.step("blind", "Refund")


def test_agent_without_supported_entrypoint_fails_closed() -> None:
    adapter = AutoGenAdapter(SimpleNamespace(name="AutoGen-ish"))
    with pytest.raises(ToolsNotObservableError, match="on_messages"):
        adapter.step("s", "Hello")


def test_missing_agent_is_rejected() -> None:
    with pytest.raises(ValueError, match="agent="):
        AutoGenAdapter()


def test_missing_autogen_raises_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def without_autogen(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.split(".")[0] in {"autogen", "autogen_agentchat", "autogen_core", "ag2"}:
            raise ImportError(f"No module named {name}")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_autogen)
    assert autogen_available() is False
    with pytest.raises(ImportError, match="pip install autogen-agentchat"):
        require_autogen()
    assert "ag2" in AUTOGEN_INSTALL_HINT


def test_execute_conversation_produces_valid_trace() -> None:
    tool = _refund_tool()
    adapter = AutoGenAdapter(FakeAssistantAgentV04([tool], _async_refund_script))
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

    root = Path(__file__).resolve().parents[2] / "examples" / "autogen_support_agent"
    adapter = load_adapter_factory(root)()
    turn = adapter.step("example", "Please refund ord_1001 for $850. APR-4242")
    assert turn.tool_calls
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.assistant_message
