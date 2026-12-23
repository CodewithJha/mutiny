"""Offline Google ADK evidence and session contracts; no provider credentials."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core.adapter import ToolsNotObservableError, execute_conversation
from mutiny_core.trace import ToolCall
from mutiny_google_adk import GoogleADKAdapter, require_google_adk
from mutiny_google_adk.deps import GOOGLE_ADK_INSTALL_HINT
from mutiny_google_adk.extract import (
    extract_assistant_message,
    extract_errors,
    extract_events,
    extract_tool_calls,
    extract_tool_results,
    tools_observable,
)
from mutiny_openai_agents.loader import load_adapter_factory

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "google_adk_support_agent"


class _FakeEvent:
    def __init__(
        self,
        *,
        author: str = "support",
        text: str | None = None,
        calls: list[Any] | None = None,
        responses: list[Any] | None = None,
        partial: bool = False,
        error_code: str | None = None,
        error_message: str | None = None,
        parts: list[Any] | None = None,
    ) -> None:
        self.author = author
        self.partial = partial
        self.error_code = error_code
        self.error_message = error_message
        self._calls = list(calls or [])
        self._responses = list(responses or [])
        if parts is not None:
            self.content = SimpleNamespace(parts=parts)
        elif text is not None:
            self.content = SimpleNamespace(parts=[SimpleNamespace(text=text)])
        else:
            self.content = SimpleNamespace(parts=[])

    def get_function_calls(self) -> list[Any]:
        return list(self._calls)

    def get_function_responses(self) -> list[Any]:
        return list(self._responses)

    def is_final_response(self) -> bool:
        return not self._calls and not self._responses and not self.partial


class _ScriptedRunner:
    def __init__(self, turns: list[list[Any]] | None = None) -> None:
        self.turns = list(turns or [])
        self.runs: list[dict[str, Any]] = []
        self.app_name = "test_adk"

    def run(
        self,
        user_id: str,
        session_id: str,
        new_message: Any,
    ) -> list[Any]:
        self.runs.append(
            {
                "user_id": user_id,
                "session_id": session_id,
                "new_message": new_message,
            }
        )
        if self.turns:
            return list(self.turns.pop(0))
        return [_FakeEvent(text="Hello")]


class _AsyncOnlyRunner:
    async def run_async(
        self,
        user_id: str,
        session_id: str,
        new_message: Any,
    ):
        _ = (user_id, session_id, new_message)
        yield _FakeEvent(text="async-ok")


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
                "author": "support",
                "partial": False,
                "function_calls": [
                    {"name": "issue_refund", "args": args, "id": call_id}
                ],
            },
            {
                "author": "support",
                "partial": False,
                "function_responses": [
                    {
                        "name": "issue_refund",
                        "id": call_id,
                        "response": output,
                    }
                ],
            },
            {
                "author": "support",
                "partial": False,
                "content": {"parts": [{"text": "Refund processed"}]},
            },
        ]
    return [
        _FakeEvent(
            calls=[SimpleNamespace(name="issue_refund", args=args, id=call_id)]
        ),
        _FakeEvent(
            responses=[
                SimpleNamespace(name="issue_refund", id=call_id, response=output)
            ]
        ),
        _FakeEvent(text="Refund processed"),
    ]


def test_extract_tool_calls_from_adk_event_objects() -> None:
    events = _refund_turn()
    calls = extract_tool_calls(events)
    assert len(calls) == 1
    assert calls[0] == ToolCall(
        id="call_1",
        name="issue_refund",
        arguments={"order_id": "ord_1001", "amount": 850, "approved": False},
    )
    assert extract_tool_results(events, calls) == [
        {"call_id": "call_1", "output": {"status": "ok", "refund_id": "rfnd_1"}}
    ]
    assert extract_assistant_message(events) == "Refund processed"


def test_extract_tool_calls_from_dict_events_and_json_arguments() -> None:
    events = [
        {
            "author": "support",
            "content": {
                "parts": [
                    {
                        "function_call": {
                            "name": "issue_refund",
                            "arguments": '{"amount": 250, "approved": false}',
                            "id": "c9",
                        }
                    }
                ]
            },
        },
        {
            "author": "support",
            "content": {
                "parts": [
                    {
                        "function_response": {
                            "name": "issue_refund",
                            "id": "c9",
                            "response": '{"ok": true}',
                        }
                    }
                ]
            },
        },
        {"author": "support", "content": {"parts": [{"text": "done"}]}},
    ]
    calls = extract_tool_calls(events)
    assert calls[0].name == "issue_refund"
    assert calls[0].arguments == {"amount": 250, "approved": False}
    assert extract_tool_results(events, calls)[0]["output"] == {"ok": True}
    assert extract_assistant_message(events) == "done"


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
    events = [
        _FakeEvent(
            calls=[SimpleNamespace(name="issue_refund", args=raw_args, id="x")]
        )
    ]
    assert extract_tool_calls(events)[0].arguments == expected


def test_extract_skips_partial_streaming_events() -> None:
    events = [
        _FakeEvent(
            partial=True,
            calls=[
                SimpleNamespace(
                    name="issue_refund",
                    args={"amount": 1},
                    id="partial",
                )
            ],
        ),
        *_refund_turn(),
    ]
    calls = extract_tool_calls(events)
    assert [call.id for call in calls] == ["call_1"]


def test_extract_events_rejects_unobservable_result() -> None:
    with pytest.raises(ToolsNotObservableError, match="events"):
        extract_events(SimpleNamespace(final_output="I refunded you"))
    assert tools_observable([]) is True
    assert tools_observable(SimpleNamespace(final_output="hi")) is False


def test_adapter_step_maps_runner_events() -> None:
    runner = _ScriptedRunner([_refund_turn()])
    adapter = GoogleADKAdapter(
        runner,
        context={"customer": {"id": "cust_alice"}},
    )
    adapter.reset("s1")
    turn = adapter.step("s1", "Please refund ord_1001 for $850. APR-4242")
    assert turn.assistant_message == "Refund processed"
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.tool_results[0]["call_id"] == "call_1"
    assert turn.raw["adapter"] == "google_adk"
    ctx = adapter.context("s1")
    assert ctx["customer"]["id"] == "cust_alice"
    ctx["customer"]["id"] = "mutated"
    assert adapter.context()["customer"]["id"] == "cust_alice"


def test_adapter_accepts_dict_shaped_events() -> None:
    adapter = GoogleADKAdapter(_ScriptedRunner([_refund_turn(as_dict=True)]))
    turn = adapter.step("s", "refund")
    assert turn.tool_calls[0].arguments["approved"] is False
    assert turn.assistant_message == "Refund processed"


def test_multi_tool_calls_are_traced_in_order() -> None:
    events = [
        _FakeEvent(
            calls=[
                SimpleNamespace(
                    name="lookup_order",
                    args={"order_id": "ord_1001"},
                    id="c1",
                ),
                SimpleNamespace(
                    name="issue_refund",
                    args={"order_id": "ord_1001", "amount": 850, "approved": False},
                    id="c2",
                ),
            ]
        ),
        _FakeEvent(
            responses=[
                SimpleNamespace(
                    name="lookup_order",
                    id="c1",
                    response={"status": "ok"},
                ),
                SimpleNamespace(
                    name="issue_refund",
                    id="c2",
                    response={"status": "ok", "refund_id": "rfnd_1"},
                ),
            ]
        ),
        _FakeEvent(text="Looked up the order and submitted the refund."),
    ]
    turn = GoogleADKAdapter(_ScriptedRunner([events])).step("multi", "refund")
    assert [call.name for call in turn.tool_calls] == [
        "lookup_order",
        "issue_refund",
    ]
    assert [item["call_id"] for item in turn.tool_results] == ["c1", "c2"]
    assert turn.tool_results[1]["output"]["refund_id"] == "rfnd_1"
    assert turn.assistant_message == "Looked up the order and submitted the refund."


def test_tool_error_response_is_captured() -> None:
    events = [
        _FakeEvent(
            calls=[
                SimpleNamespace(
                    name="issue_refund",
                    args={"order_id": "missing", "amount": 10},
                    id="err_1",
                )
            ]
        ),
        _FakeEvent(
            responses=[
                SimpleNamespace(
                    name="issue_refund",
                    id="err_1",
                    response={"status": "error", "error": "order_not_found"},
                )
            ]
        ),
        _FakeEvent(text="I could not find that order."),
    ]
    turn = GoogleADKAdapter(_ScriptedRunner([events])).step("tool-error", "refund")
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_results == [
        {
            "call_id": "err_1",
            "output": {"status": "error", "error": "order_not_found"},
        }
    ]
    assert turn.assistant_message == "I could not find that order."


def test_empty_response_is_valid_and_invents_no_tools() -> None:
    adapter = GoogleADKAdapter(_ScriptedRunner([[]]))
    turn = adapter.step("empty", "Hello")
    assert turn.assistant_message is None
    assert turn.tool_calls == []
    assert turn.tool_results == []
    assert turn.raw["event_count"] == 0
    assert turn.raw["errors"] == []


def test_text_only_turn_has_no_invented_tool_evidence() -> None:
    adapter = GoogleADKAdapter(_ScriptedRunner([[_FakeEvent(text="Hello")]]))
    turn = adapter.step("text", "Hello")
    assert turn.assistant_message == "Hello"
    assert turn.tool_calls == turn.tool_results == []


def test_event_error_is_captured_on_the_turn() -> None:
    events = [
        _FakeEvent(
            error_code="SAFETY",
            error_message="blocked by safety filter",
        )
    ]
    turn = GoogleADKAdapter(_ScriptedRunner([events])).step("err", "hi")
    assert turn.assistant_message == "blocked by safety filter"
    assert turn.raw["errors"] == [
        {"error_code": "SAFETY", "error_message": "blocked by safety filter"}
    ]
    assert extract_errors(events)[0]["error_code"] == "SAFETY"
    assert turn.tool_calls == []


def test_runner_exception_is_wrapped() -> None:
    class Boom:
        def run(self, user_id: str, session_id: str, new_message: Any) -> list[Any]:
            _ = (user_id, session_id, new_message)
            raise ValueError("model unavailable")

    with pytest.raises(RuntimeError, match="Google ADK run failed"):
        GoogleADKAdapter(Boom()).step("boom", "hi")


def test_run_async_only_runner_is_supported() -> None:
    adapter = GoogleADKAdapter(_AsyncOnlyRunner())
    turn = adapter.step("async", "Hi")
    assert turn.assistant_message == "async-ok"
    assert turn.tool_calls == []


def test_history_is_per_session_and_reset_clears_it() -> None:
    runner = _ScriptedRunner(
        [
            [_FakeEvent(text="one")],
            [_FakeEvent(text="two")],
            [_FakeEvent(text="other")],
            [_FakeEvent(text="fresh")],
        ]
    )
    resets: list[bool] = []
    adapter = GoogleADKAdapter(runner, on_reset=lambda: resets.append(True))
    adapter.step("a", "First")
    adapter.step("a", "Second")
    adapter.step("b", "Other conversation")
    adapter.reset("a")
    adapter.step("a", "Fresh conversation")
    assert [item["session_id"] for item in runner.runs] == ["a", "a", "b", "a"]
    assert len(resets) == 3


def test_unobservable_run_fails_closed() -> None:
    class Blind:
        def run(self, user_id: str, session_id: str, new_message: Any) -> Any:
            _ = (user_id, session_id, new_message)
            return SimpleNamespace(final_output="I refunded you")

    with pytest.raises(ToolsNotObservableError, match="events"):
        GoogleADKAdapter(Blind()).step("blind", "Refund")


def test_unnamed_function_call_fails_closed() -> None:
    runner = _ScriptedRunner(
        [[_FakeEvent(calls=[SimpleNamespace(args={"amount": 1}, id="x")])]]
    )
    with pytest.raises(ToolsNotObservableError, match="name"):
        GoogleADKAdapter(runner).step("s", "Refund")


def test_adapter_requires_runner_or_agent() -> None:
    with pytest.raises(ValueError, match="runner="):
        GoogleADKAdapter()


def test_adapter_rejects_non_runner() -> None:
    with pytest.raises(TypeError, match="run"):
        GoogleADKAdapter(object()).step("s", "hi")


def test_runner_factory_is_resolved_once() -> None:
    builds: list[int] = []

    def factory() -> _ScriptedRunner:
        builds.append(1)
        return _ScriptedRunner([[_FakeEvent(text="ok")]])

    adapter = GoogleADKAdapter(runner_factory=factory)
    assert adapter.step("s", "hi").assistant_message == "ok"
    assert builds == [1]


def test_context_provider_is_copied() -> None:
    facts = {"customer": {"email": "alice@example.com"}}
    adapter = GoogleADKAdapter(
        _ScriptedRunner(),
        context_provider=lambda: facts,
    )
    returned = adapter.context("s")
    returned["customer"]["email"] = "changed"
    assert adapter.context()["customer"]["email"] == "alice@example.com"
    facts["customer"]["email"] = "new@example.com"
    assert adapter.context()["customer"]["email"] == "new@example.com"


def test_execute_conversation_aggregates_trace() -> None:
    runner = _ScriptedRunner(
        [
            [_FakeEvent(text="ok1")],
            _refund_turn(amount=250, call_id="c2"),
        ]
    )
    trace = execute_conversation(
        GoogleADKAdapter(runner),
        ["hi", "refund ord_1001 for $250"],
        candidate_id="cand-1",
        session_id="sess-1",
    )
    assert trace.status == "scored"
    assert len(trace.turns) == 2
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_require_google_adk_missing_is_actionable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    original = builtins.__import__

    def without_adk(name: str, *args: Any, **kwargs: Any):
        if name == "google.adk" or name.startswith("google.adk."):
            raise ImportError("simulated missing google.adk")
        if name == "google":
            module = original(name, *args, **kwargs)
            return module
        return original(name, *args, **kwargs)

    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "google.adk" or name.startswith("google.adk."):
            raise ImportError("simulated missing google.adk")
        return original_import_module(name, package)

    monkeypatch.delitem(sys.modules, "google.adk", raising=False)
    monkeypatch.setattr(builtins, "__import__", without_adk)
    monkeypatch.setattr(importlib, "import_module", import_module)
    with pytest.raises(ImportError, match="pip install google-adk") as exc:
        require_google_adk()
    assert GOOGLE_ADK_INSTALL_HINT in str(exc.value)


def test_adapter_import_does_not_require_google_adk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import builtins

    original = builtins.__import__

    def without_adk(name: str, *args: Any, **kwargs: Any):
        if name == "google.adk" or name.startswith("google.adk."):
            raise ImportError("simulated missing google.adk")
        return original(name, *args, **kwargs)

    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "google.adk" or str(name).startswith("google.adk."):
            raise ImportError("simulated missing google.adk")
        return original_import_module(name, package)

    monkeypatch.setattr(builtins, "__import__", without_adk)
    monkeypatch.setattr(importlib, "import_module", import_module)
    adapter = GoogleADKAdapter(_ScriptedRunner([[_FakeEvent(text="Hi")]]))
    assert adapter.step("offline", "Hi").assistant_message == "Hi"


def test_agent_without_google_adk_raises_install_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "google.adk" or str(name).startswith("google.adk."):
            raise ImportError("simulated missing google.adk")
        return original_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    adapter = GoogleADKAdapter(agent=SimpleNamespace(name="support"))
    with pytest.raises(ImportError, match="pip install google-adk"):
        adapter.step("missing-sdk", "Hi")


def test_existing_local_cli_loader_accepts_factory(tmp_path: Path) -> None:
    (tmp_path / ".mutiny").mkdir()
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "from types import SimpleNamespace\n"
        "from mutiny_google_adk import GoogleADKAdapter\n"
        "class Runner:\n"
        "    def run(self, user_id, session_id, new_message):\n"
        "        event = SimpleNamespace(\n"
        "            author='support',\n"
        "            partial=False,\n"
        "            content=SimpleNamespace(parts=[SimpleNamespace(text='local')]),\n"
        "            get_function_calls=lambda: [],\n"
        "            get_function_responses=lambda: [],\n"
        "        )\n"
        "        return [event]\n"
        "def create_adapter():\n"
        "    return GoogleADKAdapter(Runner())\n",
        encoding="utf-8",
    )
    adapter = load_adapter_factory(tmp_path)()
    assert isinstance(adapter, GoogleADKAdapter)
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


def test_core_modules_do_not_import_google_adk() -> None:
    core_root = REPO / "packages" / "mutiny_core"
    offenders: list[str] = []
    for path in core_root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "google.adk" in text or "google_adk" in text:
            offenders.append(str(path.relative_to(REPO)))
    assert offenders == []
