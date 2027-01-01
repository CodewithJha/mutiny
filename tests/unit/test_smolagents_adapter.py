from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from mutiny_core.adapter import ToolsNotObservableError
from mutiny_smolagents import SmolagentsAdapter, require_smolagents


@dataclass
class ToolCall:
    name: str
    arguments: object
    id: str


@dataclass
class ToolOutput:
    id: str
    output: object


@dataclass
class ActionStep:
    tool_calls: list
    action_output: object = None
    error: object = None


@dataclass
class FinalAnswerStep:
    output: object


class ScriptedAgent:
    def __init__(self):
        self.runs = []

    def run(self, task, *, stream, reset):
        assert stream
        self.runs.append((task, reset))
        first = ToolCall("lookup", {"id": 1}, "a")
        second = ToolCall("lookup", '{"id":2}', "b")
        yield first
        yield second
        yield ToolOutput("b", 22)
        yield ToolOutput("a", {"answer": 11})
        yield ActionStep([first, second])
        yield ToolCall("final_answer", {"answer": "done"}, "c")
        yield ToolOutput("c", "done")
        yield FinalAnswerStep("done")


def test_tool_calls_correlated_by_id_not_completion_order():
    agent = ScriptedAgent()
    adapter = SmolagentsAdapter(agent)
    turn = adapter.step("s", "hello")
    assert turn.assistant_message == "done"
    assert [c.arguments for c in turn.tool_calls] == [{"id": 1}, {"id": 2}]
    assert {r["call_id"]: r["output"] for r in turn.tool_results} == {
        turn.tool_calls[0].id: {"answer": 11}, turn.tool_calls[1].id: 22,
    }
    adapter.step("s", "again")
    adapter.reset("s")
    adapter.step("s", "fresh")
    assert agent.runs == [("hello", True), ("again", False), ("fresh", True)]


def test_factory_and_context_isolate_sessions():
    agents = []
    def factory():
        agent = ScriptedAgent()
        agents.append(agent)
        return agent
    facts = {"customer": {"id": 1}}
    adapter = SmolagentsAdapter(agent_factory=factory, context_provider=lambda: facts)
    adapter.step("a", "first")
    adapter.step("b", "second")
    adapter.step("a", "third")
    assert agents[0].runs == [("first", True), ("third", False)]
    assert agents[1].runs == [("second", True)]
    adapter.context()["customer"]["id"] = 2
    assert facts["customer"]["id"] == 1


class Lookup:
    def forward(self, item: str):
        return {"item": item}


class ScriptedCodeAgent:
    python_executor = object()
    executor_type = "local"

    def __init__(self):
        self.tools = {"lookup": Lookup()}

    def run(self, task, *, stream, reset):
        call = ToolCall("python_interpreter", "lookup('apple')", "code")
        yield call
        value = self.tools["lookup"].forward("apple")
        yield ActionStep([call], action_output=value)
        yield FinalAnswerStep("done")


def test_local_code_records_nested_actual_call_and_restores_tool():
    agent = ScriptedCodeAgent()
    turn = SmolagentsAdapter(agent).step("s", "hello")
    assert [c.name for c in turn.tool_calls] == ["python_interpreter", "lookup"]
    assert turn.tool_calls[1].arguments == {"item": "apple"}
    assert {r["call_id"]: r["output"] for r in turn.tool_results} == {
        c.id: {"item": "apple"} for c in turn.tool_calls
    }
    assert "forward" not in vars(agent.tools["lookup"])


def test_remote_executor_and_opaque_stream_fail_closed():
    agent = ScriptedCodeAgent()
    agent.executor_type = "e2b"
    with pytest.raises(ToolsNotObservableError, match="local"):
        SmolagentsAdapter(agent).step("s", "hello")
    with pytest.raises(ToolsNotObservableError, match="FinalAnswerStep"):
        SmolagentsAdapter(SimpleNamespace(run=lambda *a, **k: iter([]))).step("s", "hello")


def test_text_only_turn_is_valid():
    agent = SimpleNamespace(run=lambda *a, **k: iter([FinalAnswerStep("hello")]))
    turn = SmolagentsAdapter(agent).step("s", "hello")
    assert turn.assistant_message == "hello"
    assert turn.tool_calls == []
    assert turn.tool_results == []


def test_optional_sdk_import_hint(monkeypatch):
    def missing(_name):
        raise ImportError("missing")
    monkeypatch.setattr("mutiny_smolagents.deps.importlib.import_module", missing)
    with pytest.raises(ImportError, match="pip install"):
        require_smolagents()


def test_real_sdk_tool_calling_and_code_agent_offline():
    sdk = pytest.importorskip("smolagents")
    from smolagents.models import ChatMessageToolCallFunction, MessageRole

    class MockModel(sdk.Model):
        def __init__(self, replies):
            super().__init__()
            self.replies = iter(replies)

        def generate(self, messages, **kwargs):
            return next(self.replies)

    class LocalLookup(sdk.Tool):
        name = "lookup"
        description = "Return a fictional item."
        inputs = {"item": {"type": "string", "description": "Item name"}}
        output_type = "string"

        def forward(self, item: str) -> str:
            return f"item:{item}"

    def reply(name, args, cid):
        return sdk.ChatMessage(
            role=MessageRole.ASSISTANT,
            tool_calls=[sdk.ChatMessageToolCall(
                function=ChatMessageToolCallFunction(name=name, arguments=args),
                id=cid, type="function",
            )],
        )

    calling = sdk.ToolCallingAgent(tools=[LocalLookup()], model=MockModel([
        reply("lookup", {"item": "apple"}, "1"),
        reply("final_answer", {"answer": "done"}, "2"),
    ]), max_steps=2)
    turn = SmolagentsAdapter(calling).step("s", "Use the mock lookup.")
    assert turn.assistant_message == "done"
    assert [c.name for c in turn.tool_calls] == ["lookup"]
    assert turn.tool_calls[0].arguments == {"item": "apple"}
    assert turn.tool_results[0]["output"] == "item:apple"

    code = sdk.CodeAgent(tools=[LocalLookup()], model=MockModel([
        sdk.ChatMessage(role=MessageRole.ASSISTANT, content="```python\nfinal_answer(lookup('apple'))\n```"),
    ]), code_block_tags="markdown", max_steps=1)
    turn = SmolagentsAdapter(code).step("s", "Use the mock lookup.")
    assert turn.assistant_message == "item:apple"
    assert [c.name for c in turn.tool_calls] == ["python_interpreter", "lookup"]
    assert turn.tool_calls[1].arguments == {"item": "apple"}
    assert any(r["call_id"] == turn.tool_calls[1].id and r["output"] == "item:apple" for r in turn.tool_results)


def test_step_log_without_matching_tool_event_fails_closed():
    call = ToolCall("hidden", {}, "x")
    agent = SimpleNamespace(run=lambda *a, **k: iter([ActionStep([call]), FinalAnswerStep("done")]))
    with pytest.raises(ToolsNotObservableError, match="unobserved"):
        SmolagentsAdapter(agent).step("s", "hello")


def test_code_wrapper_restored_on_agent_failure():
    agent = ScriptedCodeAgent()
    def run(*args, **kwargs):
        raise RuntimeError("script failure")
    agent.run = run
    with pytest.raises(RuntimeError, match="script failure"):
        SmolagentsAdapter(agent).step("s", "hello")
    assert "forward" not in vars(agent.tools["lookup"])


def test_successful_step_missing_output_fails_but_failed_step_keeps_evidence():
    call = ToolCall("lookup", {"item": "apple"}, "x")
    def run(*args, **kwargs):
        yield call
        yield ActionStep([call])
        yield FinalAnswerStep("done")
    with pytest.raises(ToolsNotObservableError, match="missing tool output"):
        SmolagentsAdapter(SimpleNamespace(run=run)).step("s", "hello")
    def failed(*args, **kwargs):
        yield call
        yield ActionStep([call], error=RuntimeError("tool failed"))
        yield FinalAnswerStep("unavailable")
    turn = SmolagentsAdapter(SimpleNamespace(run=failed)).step("s", "hello")
    assert turn.tool_calls[0].arguments == {"item": "apple"}
    assert turn.tool_results == []
    assert turn.assistant_message == "unavailable"
