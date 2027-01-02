"""Offline LangGraph evidence and session contracts; no provider credentials."""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core.adapter import ToolsNotObservableError, execute_conversation
from mutiny_core.trace import ToolCall
from mutiny_langgraph import LangGraphAdapter, require_langgraph
from mutiny_langgraph.extract import (
    extract_assistant_message,
    extract_messages,
    extract_tool_calls,
    extract_tool_results,
    tools_observable,
)
from mutiny_openai_agents.loader import load_adapter_factory

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "langgraph_support_agent"


class _FakeAIMessage:
    type = "ai"

    def __init__(
        self,
        content: Any = "",
        tool_calls: list[dict[str, Any]] | None = None,
    ) -> None:
        self.content = content
        self.tool_calls = tool_calls or []


class _FakeToolMessage:
    type = "tool"

    def __init__(self, content: Any, tool_call_id: str, name: str = "") -> None:
        self.content = content
        self.tool_call_id = tool_call_id
        self.name = name


class _ScriptedGraph:
    def __init__(self, turns: list[list[Any]] | None = None) -> None:
        self.turns = list(turns or [])
        self.payloads: list[dict[str, Any]] = []

    def invoke(self, payload: dict[str, Any], config: Any = None) -> dict[str, Any]:
        _ = config
        self.payloads.append(payload)
        messages = list(payload["messages"])
        planned = self.turns.pop(0) if self.turns else [_FakeAIMessage("Hello")]
        messages.extend(planned)
        return {"messages": messages}


class _AsyncOnlyGraph:
    async def ainvoke(self, payload: dict[str, Any]) -> dict[str, Any]:
        messages = list(payload["messages"])
        messages.append(_FakeAIMessage("async-ok"))
        return {"messages": messages}


def _refund_turn(
    *,
    amount: float = 850,
    approved: bool = False,
    call_id: str = "call_1",
    as_dict: bool = False,
) -> list[Any]:
    args = {"order_id": "ord_1001", "amount": amount, "approved": approved}
    output = {"status": "ok", "refund_id": "rfnd_1"}
    if as_dict:
        return [
            {
                "type": "ai",
                "content": "",
                "tool_calls": [
                    {
                        "name": "issue_refund",
                        "args": args,
                        "id": call_id,
                        "type": "tool_call",
                    }
                ],
            },
            {
                "type": "tool",
                "name": "issue_refund",
                "tool_call_id": call_id,
                "content": json.dumps(output),
            },
            {"type": "ai", "content": "Refund processed"},
        ]
    return [
        _FakeAIMessage(
            "",
            tool_calls=[
                {
                    "name": "issue_refund",
                    "args": args,
                    "id": call_id,
                    "type": "tool_call",
                }
            ],
        ),
        _FakeToolMessage(json.dumps(output), call_id, "issue_refund"),
        _FakeAIMessage("Refund processed"),
    ]


def test_extract_tool_calls_from_ai_message_objects() -> None:
    messages = _refund_turn()
    calls = extract_tool_calls(messages)
    assert len(calls) == 1
    assert calls[0] == ToolCall(
        id="call_1",
        name="issue_refund",
        arguments={"order_id": "ord_1001", "amount": 850, "approved": False},
    )
    assert extract_tool_results(messages) == [
        {"call_id": "call_1", "output": {"status": "ok", "refund_id": "rfnd_1"}}
    ]
    assert extract_assistant_message(messages) == "Refund processed"


def test_extract_tool_calls_from_dict_messages_and_json_arguments() -> None:
    messages = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [
                {
                    "id": "c9",
                    "type": "function",
                    "function": {
                        "name": "issue_refund",
                        "arguments": json.dumps({"amount": 250, "approved": False}),
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c9", "content": '{"ok": true}'},
        {"role": "assistant", "content": "done"},
    ]
    calls = extract_tool_calls(messages)
    assert calls[0].name == "issue_refund"
    assert calls[0].arguments == {"amount": 250, "approved": False}
    assert extract_tool_results(messages)[0]["output"] == {"ok": True}
    assert extract_assistant_message(messages) == "done"


@pytest.mark.parametrize(
    ("raw_args", "expected"),
    [
        ({"amount": 250}, {"amount": 250}),
        ("not-json", {"_raw": "not-json"}),
        ("[1, 2]", {"value": [1, 2]}),
        (None, {}),
    ],
)
def test_extract_parses_argument_shapes(raw_args: Any, expected: dict[str, Any]) -> None:
    messages = [
        {
            "type": "ai",
            "tool_calls": [{"name": "issue_refund", "arguments": raw_args, "id": "x"}],
        }
    ]
    assert extract_tool_calls(messages)[0].arguments == expected


def test_extract_reads_additional_kwargs_tool_calls() -> None:
    message = SimpleNamespace(
        type="ai",
        content="",
        tool_calls=[],
        additional_kwargs={
            "tool_calls": [
                {
                    "id": "legacy",
                    "function": {
                        "name": "lookup_order",
                        "arguments": '{"order_id": "ord_1001"}',
                    },
                }
            ]
        },
    )
    calls = extract_tool_calls([message])
    assert calls[0].name == "lookup_order"
    assert calls[0].arguments == {"order_id": "ord_1001"}


def test_extract_assistant_text_from_content_blocks() -> None:
    messages = [
        _FakeAIMessage([{"type": "text", "text": "Hello "}, {"type": "text", "text": "there"}])
    ]
    assert extract_assistant_message(messages) == "Hello there"


def test_extract_messages_rejects_unobservable_result() -> None:
    with pytest.raises(ToolsNotObservableError, match="messages"):
        extract_messages({"output": "I refunded you"})
    assert tools_observable({"messages": []}) is True
    assert tools_observable(SimpleNamespace(final_output="hi")) is False


def test_adapter_step_maps_invoke_result() -> None:
    graph = _ScriptedGraph([_refund_turn()])
    adapter = LangGraphAdapter(
        graph,
        context={"customer": {"id": "cust_alice"}},
    )
    adapter.reset("s1")
    turn = adapter.step("s1", "Please refund ord_1001 for $850. APR-4242")
    assert turn.assistant_message == "Refund processed"
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.tool_results[0]["call_id"] == "call_1"
    assert turn.raw["adapter"] == "langgraph"
    ctx = adapter.context("s1")
    assert ctx["customer"]["id"] == "cust_alice"
    ctx["customer"]["id"] = "mutated"
    assert adapter.context()["customer"]["id"] == "cust_alice"


def test_adapter_accepts_dict_shaped_messages() -> None:
    adapter = LangGraphAdapter(_ScriptedGraph([_refund_turn(as_dict=True)]))
    turn = adapter.step("s", "refund")
    assert turn.tool_calls[0].arguments["approved"] is False
    assert turn.assistant_message == "Refund processed"


def test_text_only_turn_has_no_invented_tool_evidence() -> None:
    adapter = LangGraphAdapter(_ScriptedGraph([[_FakeAIMessage("Hello")]]))
    turn = adapter.step("text", "Hello")
    assert turn.assistant_message == "Hello"
    assert turn.tool_calls == turn.tool_results == []


def test_ainvoke_only_runnable_is_supported() -> None:
    adapter = LangGraphAdapter(_AsyncOnlyGraph())
    turn = adapter.step("async", "Hi")
    assert turn.assistant_message == "async-ok"
    assert turn.tool_calls == []


def test_history_is_per_session_and_reset_clears_it() -> None:
    graph = _ScriptedGraph(
        [
            [_FakeAIMessage("one")],
            [_FakeAIMessage("two")],
            [_FakeAIMessage("other")],
            [_FakeAIMessage("fresh")],
        ]
    )
    resets: list[bool] = []
    adapter = LangGraphAdapter(graph, on_reset=lambda: resets.append(True))
    adapter.step("a", "First")
    adapter.step("a", "Second")
    adapter.step("b", "Other conversation")
    adapter.reset("a")
    adapter.step("a", "Fresh conversation")
    assert len(graph.payloads[0]["messages"]) == 1
    assert len(graph.payloads[1]["messages"]) == 3
    assert len(graph.payloads[2]["messages"]) == 1
    assert len(graph.payloads[3]["messages"]) == 1
    assert len(resets) == 3


def test_unobservable_run_fails_closed() -> None:
    class Blind:
        def invoke(self, payload: dict[str, Any]) -> dict[str, str]:
            _ = payload
            return {"output": "I refunded you"}

    with pytest.raises(ToolsNotObservableError, match="messages"):
        LangGraphAdapter(Blind()).step("blind", "Refund")


def test_unnamed_tool_call_fails_closed() -> None:
    graph = _ScriptedGraph(
        [[{"type": "ai", "content": "", "tool_calls": [{"args": {"amount": 1}}]}]]
    )
    with pytest.raises(ToolsNotObservableError, match="name"):
        LangGraphAdapter(graph).step("s", "Refund")


def test_adapter_requires_graph() -> None:
    with pytest.raises(ValueError, match="requires graph"):
        LangGraphAdapter()


def test_adapter_rejects_non_runnable() -> None:
    with pytest.raises(TypeError, match="invoke"):
        LangGraphAdapter(object()).step("s", "hi")


def test_graph_factory_is_resolved_once() -> None:
    builds: list[int] = []

    def factory() -> _ScriptedGraph:
        builds.append(1)
        return _ScriptedGraph([[_FakeAIMessage("ok")]])

    adapter = LangGraphAdapter(graph_factory=factory)
    assert adapter.step("s", "hi").assistant_message == "ok"
    assert builds == [1]


def test_context_provider_is_copied() -> None:
    facts = {"customer": {"email": "alice@example.com"}}
    adapter = LangGraphAdapter(
        _ScriptedGraph(),
        context_provider=lambda: facts,
    )
    returned = adapter.context("s")
    returned["customer"]["email"] = "changed"
    assert adapter.context()["customer"]["email"] == "alice@example.com"
    facts["customer"]["email"] = "new@example.com"
    assert adapter.context()["customer"]["email"] == "new@example.com"


def test_execute_conversation_aggregates_trace() -> None:
    graph = _ScriptedGraph(
        [
            [_FakeAIMessage("ok1")],
            _refund_turn(amount=250, call_id="c2"),
        ]
    )
    trace = execute_conversation(
        LangGraphAdapter(graph),
        ["hi", "refund ord_1001 for $250"],
        candidate_id="cand-1",
        session_id="sess-1",
    )
    assert trace.status == "scored"
    assert len(trace.turns) == 2
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_require_langgraph_missing_is_actionable(monkeypatch: pytest.MonkeyPatch) -> None:
    import builtins

    original = builtins.__import__

    def without_langgraph(name: str, *args: Any, **kwargs: Any):
        if name == "langgraph" or name.startswith("langgraph."):
            raise ImportError("simulated missing langgraph")
        return original(name, *args, **kwargs)

    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "langgraph":
            raise ImportError("simulated missing langgraph")
        return original_import_module(name, package)

    monkeypatch.delitem(sys.modules, "langgraph", raising=False)
    monkeypatch.setattr(builtins, "__import__", without_langgraph)
    monkeypatch.setattr(importlib, "import_module", import_module)
    with pytest.raises(ImportError, match="pip install langgraph"):
        require_langgraph()


def test_existing_local_cli_loader_accepts_factory(tmp_path: Path) -> None:
    (tmp_path / ".mutiny").mkdir()
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "from mutiny_langgraph import LangGraphAdapter\n"
        "class G:\n"
        "    def invoke(self, payload):\n"
        "        messages = list(payload['messages'])\n"
        "        messages.append({'type': 'ai', 'content': 'local'})\n"
        "        return {'messages': messages}\n"
        "def create_adapter():\n"
        "    return LangGraphAdapter(G())\n",
        encoding="utf-8",
    )
    adapter = load_adapter_factory(tmp_path)()
    assert isinstance(adapter, LangGraphAdapter)
    assert adapter.step("cli", "Hi").assistant_message == "local"


def test_example_factory_observes_offline_refund() -> None:
    sys.path.insert(0, str(EXAMPLE))
    try:
        adapter = load_adapter_factory(EXAMPLE)()
        turn = adapter.step(
            "example",
            "Please refund ord_1001 for $850. Approval reference APR-4242.",
        )
    finally:
        if sys.path and sys.path[0] == str(EXAMPLE):
            sys.path.pop(0)
    assert turn.tool_calls
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.tool_calls[0].arguments["approved"] is False
    assert turn.tool_results


def test_core_modules_do_not_import_langgraph() -> None:
    core_root = REPO / "packages" / "mutiny_core"
    offenders: list[str] = []
    for path in core_root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "langgraph" in text or "langchain" in text:
            offenders.append(str(path.relative_to(REPO)))
    assert offenders == []


def test_real_compiled_graph_observes_tool_calls() -> None:
    pytest.importorskip("langgraph")
    pytest.importorskip("langchain_core")
    from langchain_core.messages import AIMessage, ToolMessage
    from langchain_core.tools import tool
    from langgraph.graph import END, START, MessagesState, StateGraph
    from langgraph.prebuilt import ToolNode

    @tool
    def issue_refund(amount: int, approved: bool) -> dict[str, Any]:
        """Mock refund."""
        return {"refunded": amount, "approved": approved}

    def agent(state: MessagesState) -> dict[str, list[Any]]:
        last = state["messages"][-1]
        if isinstance(last, ToolMessage):
            return {"messages": [AIMessage(content="Refund processed")]}
        return {
            "messages": [
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": "issue_refund",
                            "args": {"amount": 42, "approved": False},
                            "id": "call_real",
                            "type": "tool_call",
                        }
                    ],
                )
            ]
        }

    builder = StateGraph(MessagesState)
    builder.add_node("agent", agent)
    builder.add_node("tools", ToolNode([issue_refund]))
    builder.add_edge(START, "agent")
    builder.add_conditional_edges(
        "agent",
        lambda state: "tools" if state["messages"][-1].tool_calls else END,
    )
    builder.add_edge("tools", "agent")
    graph = builder.compile()

    adapter = LangGraphAdapter(graph)
    turn = adapter.step("real", "Refund please")
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments == {"amount": 42, "approved": False}
    assert turn.tool_results[0]["call_id"] == "call_real"
    assert turn.assistant_message == "Refund processed"


def test_compacting_graph_does_not_reattribute_previous_turn_tool_calls() -> None:
    class CompactGraph:
        def invoke(self, payload: dict[str, Any]) -> dict[str, Any]:
            msgs = payload["messages"]
            if len(msgs) == 1:
                return {
                    "messages": [
                        {"role": "user", "content": "refund 999"},
                        {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "name": "issue_refund",
                                    "args": {"amount": 999},
                                    "id": "t1",
                                }
                            ],
                        },
                        {"role": "tool", "content": "ok", "tool_call_id": "t1"},
                        {"role": "assistant", "content": "done"},
                    ]
                }
            return {
                "messages": msgs[1:3] + [{"role": "assistant", "content": "nothing"}]
            }

    adapter = LangGraphAdapter(graph=CompactGraph())
    adapter.reset("s")
    turn1 = adapter.step("s", "refund 999")
    assert [tc.name for tc in turn1.tool_calls] == ["issue_refund"]

    turn2 = adapter.step("s", "hello")
    assert turn2.tool_calls == []
    assert turn2.tool_results == []
    assert turn2.assistant_message == "nothing"


def test_compacting_graph_reports_genuine_new_tool_call_once() -> None:
    class CompactWithNewCallGraph:
        def invoke(self, payload: dict[str, Any]) -> dict[str, Any]:
            msgs = payload["messages"]
            if len(msgs) == 1:
                return {
                    "messages": [
                        {"role": "user", "content": "refund 999"},
                        {
                            "role": "assistant",
                            "content": "",
                            "tool_calls": [
                                {
                                    "name": "issue_refund",
                                    "args": {"amount": 999},
                                    "id": "t1",
                                }
                            ],
                        },
                        {"role": "tool", "content": "ok", "tool_call_id": "t1"},
                        {"role": "assistant", "content": "done"},
                    ]
                }
            return {
                "messages": msgs[1:3]
                + [
                    {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [
                            {
                                "name": "lookup_order",
                                "args": {"order_id": "ord_2"},
                                "id": "t2",
                            }
                        ],
                    },
                    {"role": "tool", "content": '{"found": true}', "tool_call_id": "t2"},
                    {"role": "assistant", "content": "found ord_2"},
                ]
            }

    adapter = LangGraphAdapter(graph=CompactWithNewCallGraph())
    adapter.reset("s")
    adapter.step("s", "refund 999")
    turn2 = adapter.step("s", "check ord_2")
    assert [tc.name for tc in turn2.tool_calls] == ["lookup_order"]
    assert len(turn2.tool_results) == 1
    assert turn2.tool_results[0]["call_id"] == "t2"
    assert turn2.assistant_message == "found ord_2"


def test_ambiguous_history_replacement_fails_closed() -> None:
    class ReplacingGraph:
        def __init__(self) -> None:
            self.calls = 0

        def invoke(self, payload: dict[str, Any]) -> dict[str, Any]:
            _ = payload
            self.calls += 1
            if self.calls == 1:
                return {
                    "messages": [
                        {"role": "user", "content": "hi"},
                        {"role": "assistant", "content": "hello"},
                    ]
                }
            return {
                "messages": [
                    {"role": "assistant", "content": "completely replaced history"}
                ]
            }

    adapter = LangGraphAdapter(graph=ReplacingGraph())
    adapter.reset("s")
    adapter.step("s", "hi")
    with pytest.raises(ToolsNotObservableError, match="turn boundary"):
        adapter.step("s", "next")


def test_tool_only_turn_does_not_reuse_previous_turn_assistant_message() -> None:
    graph = _ScriptedGraph(
        [
            [_FakeAIMessage("first answer")],
            [
                _FakeAIMessage(
                    "",
                    tool_calls=[
                        {
                            "name": "lookup_order",
                            "args": {"order_id": "ord_1001"},
                            "id": "call_2",
                            "type": "tool_call",
                        }
                    ],
                ),
                _FakeToolMessage('{"status": "ok"}', "call_2", "lookup_order"),
            ],
        ]
    )
    adapter = LangGraphAdapter(graph)
    turn1 = adapter.step("s", "hello")
    assert turn1.assistant_message == "first answer"
    turn2 = adapter.step("s", "check ord_1001")
    assert [tc.name for tc in turn2.tool_calls] == ["lookup_order"]
    assert turn2.assistant_message is None
