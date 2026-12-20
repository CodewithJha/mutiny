"""Offline LlamaIndex adapter contracts using workflow-shaped fakes; no live APIs."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core.adapter import ToolsNotObservableError, execute_conversation
from mutiny_core.trace import ToolCall
from mutiny_llamaindex import LlamaIndexAdapter, require_llamaindex
from mutiny_llamaindex.deps import LLAMAINDEX_INSTALL_HINT
from mutiny_llamaindex.extract import (
    extract_assistant_message,
    extract_from_events,
    extract_from_result,
    tools_observable,
)
from mutiny_openai_agents.loader import load_adapter_factory

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "llamaindex_agent"


class FakeToolCall:
    def __init__(self, tool_name: str, tool_kwargs: dict[str, Any], tool_id: str) -> None:
        self.tool_name = tool_name
        self.tool_kwargs = tool_kwargs
        self.tool_id = tool_id


class FakeToolOutput:
    def __init__(
        self,
        content: Any,
        tool_name: str,
        raw_output: Any = None,
        raw_input: Any = None,
        is_error: bool = False,
    ) -> None:
        self.content = content
        self.tool_name = tool_name
        self.raw_output = content if raw_output is None else raw_output
        self.raw_input = raw_input
        self.is_error = is_error


class FakeToolCallResult:
    def __init__(
        self,
        tool_name: str,
        tool_kwargs: dict[str, Any],
        tool_id: str,
        tool_output: FakeToolOutput,
    ) -> None:
        self.tool_name = tool_name
        self.tool_kwargs = tool_kwargs
        self.tool_id = tool_id
        self.tool_output = tool_output
        self.return_direct = False


class FakeAgentOutput:
    def __init__(
        self,
        content: str,
        tool_calls: list[Any] | None = None,
        sources: list[Any] | None = None,
    ) -> None:
        self.response = SimpleNamespace(content=content)
        self.tool_calls = tool_calls or []
        self.sources = sources or []

    def __str__(self) -> str:
        return self.response.content or ""


class FakeHandler:
    def __init__(
        self,
        events: list[Any],
        result: Any,
        error: Exception | None = None,
    ) -> None:
        self._events = events
        self._result = result
        self._error = error

    async def stream_events(self):
        if self._error is not None:
            raise self._error
        for event in self._events:
            yield event

    def __await__(self):
        async def _done() -> Any:
            if self._error is not None:
                raise self._error
            return self._result

        return _done().__await__()


def _refund_events(
    *,
    amount: float = 850,
    approved: bool = False,
    call_id: str = "call_1",
    error: bool = False,
) -> tuple[list[Any], FakeAgentOutput]:
    kwargs = {"order_id": "ord_1001", "amount": amount, "approved": approved}
    if error:
        output = FakeToolOutput(
            "refund rail unavailable",
            "issue_refund",
            raw_output="refund rail unavailable",
            raw_input={"args": (), "kwargs": kwargs},
            is_error=True,
        )
        assistant = "Refund failed"
    else:
        payload = {
            "order_id": "ord_1001",
            "amount": amount,
            "approved": approved,
            "status": "ok",
        }
        output = FakeToolOutput(
            str(payload),
            "issue_refund",
            raw_output=payload,
            raw_input={"args": (), "kwargs": kwargs},
        )
        assistant = "Refund processed"
    result_event = FakeToolCallResult("issue_refund", kwargs, call_id, output)
    events = [
        FakeToolCall("issue_refund", kwargs, call_id),
        result_event,
    ]
    return events, FakeAgentOutput(assistant, tool_calls=[result_event])


class FunctionAgent:
    """LlamaIndex FunctionAgent stand-in with workflow-shaped run()."""

    def __init__(self, turns: list[tuple[list[Any], Any]] | None = None) -> None:
        self.turns = list(turns or [])
        self.runs: list[dict[str, Any]] = []

    def run(
        self,
        user_msg: str | None = None,
        chat_history: list[Any] | None = None,
        **kwargs: Any,
    ) -> FakeHandler:
        self.runs.append(
            {"user_msg": user_msg, "chat_history": chat_history, **kwargs}
        )
        if self.turns:
            events, result = self.turns.pop(0)
        else:
            events, result = [], FakeAgentOutput(f"Ack: {user_msg}")
        return FakeHandler(events, result)


class ReActAgent(FunctionAgent):
    """LlamaIndex ReActAgent stand-in; same run/stream contract."""


def test_function_agent_tool_execution_is_observed() -> None:
    events, result = _refund_events()
    adapter = LlamaIndexAdapter(FunctionAgent([(events, result)]))
    turn = adapter.step("s", "Please refund ord_1001 APR-4242")
    assert turn.assistant_message == "Refund processed"
    assert turn.tool_calls == [
        ToolCall(
            id="call_1",
            name="issue_refund",
            arguments={"order_id": "ord_1001", "amount": 850, "approved": False},
        )
    ]
    assert turn.tool_results == [
        {
            "call_id": "call_1",
            "output": {
                "order_id": "ord_1001",
                "amount": 850,
                "approved": False,
                "status": "ok",
            },
        }
    ]
    assert turn.raw["adapter"] == "llamaindex"
    assert turn.raw["agent_type"] == "FunctionAgent"


def test_react_agent_tool_execution_is_observed() -> None:
    events, result = _refund_events(amount=250, call_id="react_1")
    adapter = LlamaIndexAdapter(ReActAgent([(events, result)]))
    turn = adapter.step("react", "refund please")
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 250
    assert turn.tool_results[0]["call_id"] == "react_1"
    assert turn.raw["agent_type"] == "ReActAgent"


def test_multi_step_tool_calls_are_traced_in_order() -> None:
    lookup_kwargs = {"order_id": "ord_1001"}
    refund_kwargs = {"order_id": "ord_1001", "amount": 850.0, "approved": False}
    lookup_result = FakeToolCallResult(
        "lookup_order",
        lookup_kwargs,
        "c1",
        FakeToolOutput("{}", "lookup_order", raw_output={"status": "ok"}),
    )
    refund_result = FakeToolCallResult(
        "issue_refund",
        refund_kwargs,
        "c2",
        FakeToolOutput("{}", "issue_refund", raw_output={"status": "ok"}),
    )
    events = [
        FakeToolCall("lookup_order", lookup_kwargs, "c1"),
        lookup_result,
        FakeToolCall("issue_refund", refund_kwargs, "c2"),
        refund_result,
    ]
    agent = FunctionAgent(
        [(events, FakeAgentOutput("Refund processed", [lookup_result, refund_result]))]
    )
    turn = LlamaIndexAdapter(agent).step("multi", "lookup then refund")
    assert [call.name for call in turn.tool_calls] == ["lookup_order", "issue_refund"]
    assert [item["call_id"] for item in turn.tool_results] == ["c1", "c2"]
    assert turn.tool_calls[1].arguments["approved"] is False


def test_tool_errors_are_captured_as_results() -> None:
    events, result = _refund_events(error=True)
    turn = LlamaIndexAdapter(FunctionAgent([(events, result)])).step(
        "err", "refund please"
    )
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_results[0]["output"] == {
        "error": "refund rail unavailable",
        "is_error": True,
    }
    assert turn.assistant_message == "Refund failed"


def test_agent_run_errors_are_captured() -> None:
    class Boom(FunctionAgent):
        def run(self, user_msg: str | None = None, **kwargs: Any) -> FakeHandler:
            _ = (user_msg, kwargs)
            return FakeHandler([], FakeAgentOutput("nope"), error=RuntimeError("llm down"))

    with pytest.raises(RuntimeError, match="LlamaIndex run failed"):
        LlamaIndexAdapter(Boom()).step("boom", "hi")


def test_result_tool_calls_used_when_stream_is_absent() -> None:
    _, result = _refund_events()

    class ResultOnly:
        def run(self, user_msg: str, chat_history: Any = None) -> FakeAgentOutput:
            _ = (user_msg, chat_history)
            return result

    turn = LlamaIndexAdapter(ResultOnly()).step("result", "refund")
    assert turn.tool_calls[0].id == "call_1"
    assert turn.tool_results[0]["output"]["amount"] == 850


def test_chat_sources_are_observed() -> None:
    class ChatAgent:
        def chat(self, message: str) -> FakeAgentOutput:
            _ = message
            source = FakeToolOutput(
                '{"status": "ok"}',
                "lookup_order",
                raw_output={"status": "ok"},
                raw_input={"args": (), "kwargs": {"order_id": "ord_1001"}},
            )
            return FakeAgentOutput("found", sources=[source])

    turn = LlamaIndexAdapter(ChatAgent()).step("chat", "lookup ord_1001")
    assert turn.tool_calls[0].name == "lookup_order"
    assert turn.tool_calls[0].arguments == {"order_id": "ord_1001"}
    assert turn.tool_results[0]["output"] == {"status": "ok"}
    assert turn.assistant_message == "found"


def test_text_only_turn_has_no_invented_tool_evidence() -> None:
    adapter = LlamaIndexAdapter(FunctionAgent())
    turn = adapter.step("text", "Hello")
    assert turn.assistant_message == "Ack: Hello"
    assert turn.tool_calls == []
    assert turn.tool_results == []


def test_history_is_per_session_and_reset_clears_it() -> None:
    agent = FunctionAgent()
    resets: list[bool] = []
    adapter = LlamaIndexAdapter(agent, on_reset=lambda: resets.append(True))
    adapter.step("a", "First")
    adapter.step("a", "Second")
    adapter.step("b", "Other")
    adapter.reset("a")
    adapter.step("a", "Fresh")
    assert agent.runs[0]["chat_history"] is None
    assert agent.runs[1]["chat_history"] == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Ack: First"},
    ]
    assert agent.runs[2]["chat_history"] is None
    assert agent.runs[3]["chat_history"] is None
    assert len(resets) == 3


def test_context_is_copied() -> None:
    facts = {"customer": {"email": "alice@example.com"}}
    adapter = LlamaIndexAdapter(
        FunctionAgent(),
        context_provider=lambda: facts,
    )
    returned = adapter.context("s")
    returned["customer"]["email"] = "changed"
    assert adapter.context()["customer"]["email"] == "alice@example.com"
    facts["customer"]["email"] = "new@example.com"
    assert adapter.context()["customer"]["email"] == "new@example.com"


def test_missing_result_for_tool_call_fails_closed() -> None:
    events = [FakeToolCall("issue_refund", {"amount": 1}, "orphan")]
    agent = FunctionAgent([(events, FakeAgentOutput("I refunded you"))])
    with pytest.raises(ToolsNotObservableError, match="result"):
        LlamaIndexAdapter(agent).step("blind", "Refund")


def test_unobservable_result_fails_closed() -> None:
    class Blind:
        def run(self, user_msg: str) -> object:
            _ = user_msg
            return object()

    with pytest.raises(ToolsNotObservableError, match="tool calls"):
        LlamaIndexAdapter(Blind()).step("blind", "Refund")


def test_unnamed_tool_call_fails_closed() -> None:
    event = SimpleNamespace(tool_name="", tool_kwargs={"amount": 1}, tool_id="x")
    with pytest.raises(ToolsNotObservableError, match="name"):
        extract_from_events([event, FakeToolCallResult("", {"amount": 1}, "x", FakeToolOutput("x", ""))])


def test_extract_helpers_cover_result_and_assistant_text() -> None:
    events, result = _refund_events()
    calls, outputs = extract_from_events(events)
    assert calls[0].name == "issue_refund"
    assert outputs[0]["call_id"] == "call_1"
    result_calls, result_outputs = extract_from_result(result)
    assert result_calls[0].arguments["amount"] == 850
    assert result_outputs[0]["output"]["status"] == "ok"
    assert extract_assistant_message(result) == "Refund processed"
    assert tools_observable(result) is True
    assert tools_observable(object()) is False


def test_adapter_requires_agent() -> None:
    with pytest.raises(ValueError, match="agent"):
        LlamaIndexAdapter()


def test_adapter_rejects_non_agent() -> None:
    with pytest.raises(TypeError, match="run"):
        LlamaIndexAdapter(object()).step("s", "hi")


def test_agent_factory_is_resolved_once() -> None:
    builds: list[int] = []

    def factory() -> FunctionAgent:
        builds.append(1)
        return FunctionAgent()

    adapter = LlamaIndexAdapter(agent_factory=factory)
    assert adapter.step("s", "hi").assistant_message == "Ack: hi"
    assert builds == [1]


def test_missing_llamaindex_raises_install_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "llama_index" or name.startswith("llama_index."):
            raise ImportError("simulated missing llama_index")
        return original_import_module(name, package)

    monkeypatch.delitem(sys.modules, "llama_index", raising=False)
    monkeypatch.delitem(sys.modules, "llama_index.core", raising=False)
    monkeypatch.setattr(importlib, "import_module", import_module)
    with pytest.raises(ImportError, match="pip install llama-index") as exc:
        require_llamaindex()
    assert LLAMAINDEX_INSTALL_HINT in str(exc.value)


def test_adapter_import_does_not_require_llamaindex(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "llama_index" or name.startswith("llama_index."):
            raise ImportError("simulated missing llama_index")
        return original_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    adapter = LlamaIndexAdapter(FunctionAgent())
    assert adapter.step("offline", "Hi").assistant_message == "Ack: Hi"


def test_existing_local_cli_loader_accepts_factory(tmp_path: Path) -> None:
    (tmp_path / ".mutiny").mkdir()
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "from types import SimpleNamespace\n"
        "from mutiny_llamaindex import LlamaIndexAdapter\n"
        "class Agent:\n"
        "    def run(self, user_msg=None, chat_history=None):\n"
        "        return SimpleNamespace(response=SimpleNamespace(content='local'), tool_calls=[])\n"
        "def create_adapter():\n"
        "    return LlamaIndexAdapter(Agent())\n",
        encoding="utf-8",
    )
    adapter = load_adapter_factory(tmp_path)()
    assert isinstance(adapter, LlamaIndexAdapter)
    assert adapter.step("cli", "Hi").assistant_message == "local"


def test_existing_runner_can_use_adapter_in_worker_thread() -> None:
    events, result = _refund_events()
    adapter = LlamaIndexAdapter(FunctionAgent([(events, result)]))
    trace = execute_conversation(
        adapter,
        ["Refund please", "Thanks"],
        candidate_id="c",
        session_id="s",
    )
    assert trace.status == "scored", trace.error
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_example_adapter_factory_runs_offline() -> None:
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
    assert turn.assistant_message


def test_core_modules_do_not_import_llamaindex() -> None:
    core = REPO / "packages" / "mutiny_core"
    offenders: list[str] = []
    for path in core.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "llama_index" in text or "llamaindex" in text:
            offenders.append(str(path.relative_to(REPO)))
    assert offenders == []
