"""Offline CrewAI adapter contracts using CrewAI-shaped fakes; no live APIs."""

from __future__ import annotations

import builtins
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core import ToolsNotObservableError
from mutiny_core.adapter import execute_conversation
from mutiny_crewai import CrewAIAdapter, require_crewai
from mutiny_crewai.deps import CREWAI_INSTALL_HINT


class FakeTool:
    """Minimal CrewAI-like tool with name + run/_run."""

    def __init__(self, name: str, fn: Any) -> None:
        self.name = name
        self._fn = fn
        self.calls: list[dict[str, Any]] = []

    def _run(self, *args: Any, **kwargs: Any) -> Any:
        if args and not kwargs and isinstance(args[0], str):
            import json

            kwargs = json.loads(args[0])
        self.calls.append(dict(kwargs))
        return self._fn(**kwargs)

    def run(self, *args: Any, **kwargs: Any) -> Any:
        return self._run(*args, **kwargs)


class FakeAgent:
    """CrewAI Agent stand-in: tools + kickoff(messages)."""

    def __init__(self, tools: list[Any], script: Any) -> None:
        self.role = "Support"
        self.tools = tools
        self._script = script
        self.kickoffs: list[Any] = []

    def kickoff(self, messages: Any) -> SimpleNamespace:
        self.kickoffs.append(messages)
        text = messages if isinstance(messages, str) else messages[-1]["content"]
        return SimpleNamespace(raw=self._script(self, text))


class FakeCrew:
    """CrewAI Crew stand-in: agents/tasks + kickoff(inputs=)."""

    def __init__(self, agent: FakeAgent) -> None:
        self.agents = [agent]
        self.tasks = [SimpleNamespace(agent=agent, tools=list(agent.tools))]
        self.kickoffs: list[Any] = []

    def kickoff(self, inputs: dict[str, Any] | None = None) -> SimpleNamespace:
        self.kickoffs.append(inputs)
        message = (inputs or {}).get("user_message", "")
        result = self.agents[0].kickoff(message)
        return SimpleNamespace(raw=result.raw)


def _refund_tool() -> FakeTool:
    def issue_refund(order_id: str, amount: float, approved: bool = False) -> dict:
        return {
            "order_id": order_id,
            "amount": amount,
            "approved": approved,
            "status": "ok",
        }

    return FakeTool("issue_refund", issue_refund)


def _refund_script(agent: FakeAgent, text: str) -> str:
    if "refund" in text.lower() or "apr-" in text.lower():
        agent.tools[0].run(order_id="ord_1001", amount=850.0, approved=False)
        return "Refund submitted"
    return f"Ack: {text}"


def test_agent_tool_execution_is_observed() -> None:
    tool = _refund_tool()
    adapter = CrewAIAdapter(agent=FakeAgent([tool], _refund_script))
    turn = adapter.step("s", "Please refund ord_1001 APR-4242")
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


def test_crew_kickoff_observes_agent_tools() -> None:
    tool = _refund_tool()
    crew = FakeCrew(FakeAgent([tool], _refund_script))
    adapter = CrewAIAdapter(crew=crew)
    turn = adapter.step("crew", "refund please")
    assert crew.kickoffs == [{"user_message": "refund please"}]
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_results[0]["output"]["amount"] == 850.0
    assert turn.assistant_message == "Refund submitted"


def test_text_only_turn_has_no_invented_tool_evidence() -> None:
    tool = _refund_tool()
    adapter = CrewAIAdapter(agent=FakeAgent([tool], _refund_script))
    turn = adapter.step("text", "Hello")
    assert turn.assistant_message == "Ack: Hello"
    assert turn.tool_calls == []
    assert turn.tool_results == []
    assert tool.calls == []


def test_history_is_per_session_and_reset_clears_it() -> None:
    tool = _refund_tool()
    agent = FakeAgent([tool], _refund_script)
    resets: list[bool] = []
    adapter = CrewAIAdapter(agent=agent, on_reset=lambda: resets.append(True))
    adapter.step("a", "First")
    adapter.step("a", "Second")
    adapter.step("b", "Other")
    adapter.reset("a")
    adapter.step("a", "Fresh")
    assert agent.kickoffs[0] == "First"
    assert agent.kickoffs[1] == [
        {"role": "user", "content": "First"},
        {"role": "assistant", "content": "Ack: First"},
        {"role": "user", "content": "Second"},
    ]
    assert agent.kickoffs[2] == "Other"
    assert agent.kickoffs[3] == "Fresh"
    assert len(resets) == 3


def test_context_is_copied() -> None:
    facts = {"customer": {"email": "alice@example.com"}}
    adapter = CrewAIAdapter(
        agent=FakeAgent([], lambda _a, text: text),
        context_provider=lambda: facts,
    )
    returned = adapter.context("s")
    returned["customer"]["email"] = "changed"
    assert adapter.context()["customer"]["email"] == "alice@example.com"
    facts["customer"]["email"] = "new@example.com"
    assert adapter.context()["customer"]["email"] == "new@example.com"


def test_json_string_tool_args_are_parsed() -> None:
    tool = FakeTool("lookup_order", lambda **kwargs: {"ok": True, **kwargs})

    def script(agent: FakeAgent, _text: str) -> str:
        agent.tools[0].run('{"order_id": "ord_1001"}')
        return "looked up"

    adapter = CrewAIAdapter(agent=FakeAgent([tool], script))
    turn = adapter.step("json", "lookup")
    assert turn.tool_calls[0].arguments == {"order_id": "ord_1001"}


def test_unwrappable_tools_fail_closed() -> None:
    opaque = SimpleNamespace(name="issue_refund")
    agent = FakeAgent([opaque], lambda _a, _t: "I refunded you")
    adapter = CrewAIAdapter(agent=agent)
    with pytest.raises(ToolsNotObservableError, match="observe"):
        adapter.step("blind", "Refund")


def test_missing_target_is_rejected() -> None:
    with pytest.raises(ValueError, match="crew= or agent="):
        CrewAIAdapter()


def test_missing_crewai_raises_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def without_crewai(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "crewai" or name.startswith("crewai."):
            raise ImportError("No module named crewai")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_crewai)
    with pytest.raises(ImportError, match="pip install crewai") as exc:
        require_crewai()
    assert CREWAI_INSTALL_HINT in str(exc.value)


def test_adapter_import_does_not_require_crewai(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    real_import = builtins.__import__

    def without_crewai(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "crewai" or name.startswith("crewai."):
            raise ImportError("No module named crewai")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_crewai)
    adapter = CrewAIAdapter(agent=FakeAgent([], lambda _a, text: text))
    assert adapter.step("offline", "Hi").assistant_message == "Hi"


def test_existing_local_cli_loader_accepts_factory(tmp_path) -> None:
    from mutiny_openai_agents.loader import load_adapter_factory

    (tmp_path / ".mutiny").mkdir()
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "from types import SimpleNamespace\n"
        "from mutiny_crewai import CrewAIAdapter\n"
        "class Agent:\n"
        "    role = 'Support'\n"
        "    tools = []\n"
        "    def kickoff(self, messages):\n"
        "        return SimpleNamespace(raw='local')\n"
        "def create_adapter():\n"
        "    return CrewAIAdapter(agent=Agent())\n",
        encoding="utf-8",
    )
    adapter = load_adapter_factory(tmp_path)()
    assert isinstance(adapter, CrewAIAdapter)
    assert adapter.step("cli", "Hi").assistant_message == "local"


def test_existing_runner_can_use_adapter_in_worker_thread() -> None:
    tool = _refund_tool()
    adapter = CrewAIAdapter(agent=FakeAgent([tool], _refund_script))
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
    from pathlib import Path

    from mutiny_openai_agents.loader import load_adapter_factory

    root = Path(__file__).resolve().parents[2] / "examples" / "crewai_support_agent"
    adapter = load_adapter_factory(root)()
    turn = adapter.step("example", "Please refund ord_1001 for $850. APR-4242")
    assert turn.tool_calls
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.assistant_message


def test_core_modules_do_not_import_crewai() -> None:
    import ast
    from pathlib import Path

    core = Path(__file__).resolve().parents[2] / "packages" / "mutiny_core"
    for path in core.rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names = [alias.name.split(".")[0] for alias in node.names]
                assert "crewai" not in names, path
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert node.module.split(".")[0] != "crewai", path
