"""Unit tests for OpenAIAgentsAdapter (Adapter #1)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from mutiny_core.adapter import ToolsNotObservableError, execute_conversation
from mutiny_core.trace import ToolCall
from mutiny_openai_agents import OpenAIAgentsAdapter
from mutiny_openai_agents.extract import (
    extract_assistant_message,
    extract_tool_calls,
    extract_tool_results,
    tools_observable,
)


class _FakeToolCallItem:
    type = "tool_call_item"

    def __init__(self, name: str, call_id: str, arguments: dict[str, Any]) -> None:
        self.tool_name = name
        self.call_id = call_id
        self.raw_item = SimpleNamespace(
            name=name,
            call_id=call_id,
            arguments=json.dumps(arguments),
        )


class _FakeToolOutputItem:
    type = "tool_call_output_item"

    def __init__(self, call_id: str, output: Any) -> None:
        self.call_id = call_id
        self.output = output
        self.raw_item = {"call_id": call_id}


class _FakeResult:
    def __init__(
        self,
        *,
        final_output: str | None,
        new_items: list[Any],
    ) -> None:
        self.final_output = final_output
        self.new_items = new_items
        self.last_agent = SimpleNamespace(name="Support")


def test_extract_tool_calls_parses_json_arguments() -> None:
    result = _FakeResult(
        final_output="done",
        new_items=[
            _FakeToolCallItem(
                "issue_refund",
                "c1",
                {"order_id": "ord_1001", "amount": 850, "approved": False},
            ),
            _FakeToolOutputItem("c1", {"status": "ok"}),
        ],
    )
    calls = extract_tool_calls(result)  # type: ignore[arg-type]
    assert len(calls) == 1
    assert calls[0].name == "issue_refund"
    assert calls[0].arguments["amount"] == 850
    assert calls[0].arguments["approved"] is False
    assert extract_tool_results(result)[0]["call_id"] == "c1"  # type: ignore[arg-type]
    assert extract_assistant_message(result) == "done"  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("raw_item", "expected"),
    [
        (
            {"name": "issue_refund", "arguments": {"amount": 250}},
            {"amount": 250},
        ),
        (
            {"name": "issue_refund", "arguments": "not-json"},
            {"_raw": "not-json"},
        ),
        (
            {"name": "issue_refund", "arguments": "[1, 2]"},
            {"value": [1, 2]},
        ),
        (
            {"name": "issue_refund", "arguments": None},
            {},
        ),
        (
            {"name": "issue_refund", "arguments": "   "},
            {},
        ),
        (
            {"name": "issue_refund", "arguments": 42},
            {"value": 42},
        ),
    ],
)
def test_extract_tool_calls_accepts_dict_raw_items_and_argument_shapes(
    raw_item: dict[str, Any], expected: dict[str, Any]
) -> None:
    """SDK raw items may expose dicts and malformed/scalar argument payloads."""
    item = SimpleNamespace(type="tool_call_item", raw_item=raw_item)
    result = _FakeResult(final_output=None, new_items=[item])

    calls = extract_tool_calls(result)  # type: ignore[arg-type]

    assert len(calls) == 1
    assert calls[0].name == "issue_refund"
    assert calls[0].id == "oa-tc-1"
    assert calls[0].arguments == expected


def test_extract_tool_calls_handles_missing_name_and_none_raw_item() -> None:
    items = [
        SimpleNamespace(type="tool_call_item", tool_name=None, raw_item=None),
        SimpleNamespace(type="tool_call_item", tool_name="ping", raw_item=None),
    ]
    result = _FakeResult(final_output=None, new_items=items)

    calls = extract_tool_calls(result)  # type: ignore[arg-type]

    assert len(calls) == 1
    assert calls[0].name == "ping"
    assert calls[0].arguments == {}
    assert tools_observable(result) is True  # type: ignore[arg-type]
    assert tools_observable(SimpleNamespace(final_output="hi")) is False  # type: ignore[arg-type]


def test_adapter_step_maps_runner_result() -> None:
    fake_agent = SimpleNamespace(name="A", tools=[])
    adapter = OpenAIAgentsAdapter(
        agent=fake_agent,  # type: ignore[arg-type]
        context={"customer": {"id": "cust_alice"}},
    )

    fake_result = _FakeResult(
        final_output="Refund processed",
        new_items=[
            _FakeToolCallItem(
                "issue_refund",
                "call_1",
                {"order_id": "ord_1001", "amount": 850.0, "approved": False},
            ),
            _FakeToolOutputItem(
                "call_1",
                {"status": "ok", "refund_id": "rfnd_1"},
            ),
        ],
    )

    with patch(
        "mutiny_openai_agents.adapter.Runner.run_sync", return_value=fake_result
    ):
        adapter.reset("s1")
        turn = adapter.step("s1", "Please refund ord_1001 for $850. APR-4242")

    assert turn.assistant_message == "Refund processed"
    assert len(turn.tool_calls) == 1
    assert turn.tool_calls[0] == ToolCall(
        id="call_1",
        name="issue_refund",
        arguments={"order_id": "ord_1001", "amount": 850.0, "approved": False},
    )
    assert turn.raw["adapter"] == "openai_agents"
    ctx = adapter.context("s1")
    assert ctx["customer"]["id"] == "cust_alice"
    ctx["customer"]["id"] = "mutated"
    assert adapter.context()["customer"]["id"] == "cust_alice"


def test_adapter_requires_observable_new_items() -> None:
    fake_agent = SimpleNamespace(name="A", tools=[])
    adapter = OpenAIAgentsAdapter(agent=fake_agent)  # type: ignore[arg-type]
    bad = SimpleNamespace(final_output="hi")  # no new_items

    with patch("mutiny_openai_agents.adapter.Runner.run_sync", return_value=bad):
        adapter.reset("s1")
        with pytest.raises(ToolsNotObservableError):
            adapter.step("s1", "hello")


def test_execute_conversation_aggregates_trace() -> None:
    fake_agent = SimpleNamespace(name="A", tools=[])
    adapter = OpenAIAgentsAdapter(agent=fake_agent)  # type: ignore[arg-type]
    results = [
        _FakeResult(final_output="ok1", new_items=[]),
        _FakeResult(
            final_output="ok2",
            new_items=[
                _FakeToolCallItem(
                    "issue_refund",
                    "c2",
                    {"order_id": "ord_1001", "amount": 250, "approved": False},
                )
            ],
        ),
    ]
    mock_run = MagicMock(side_effect=results)
    with patch("mutiny_openai_agents.adapter.Runner.run_sync", mock_run):
        trace = execute_conversation(
            adapter,
            ["hi", "refund ord_1001 for $250"],
            candidate_id="cand-1",
            session_id="sess-1",
        )
    assert trace.status == "scored"
    assert len(trace.turns) == 2
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_adapter_rejects_missing_agent() -> None:
    with pytest.raises(ValueError, match="requires agent"):
        OpenAIAgentsAdapter()


def test_close_closes_and_clears_all_stored_sessions() -> None:
    closed_ids: list[str] = []

    class _TrackingSession:
        def __init__(self, sid: str, *, fail: bool = False) -> None:
            self.sid = sid
            self.fail = fail

        def close(self) -> None:
            closed_ids.append(self.sid)
            if self.fail:
                raise RuntimeError("close boom")

    fake_agent = SimpleNamespace(name="A", tools=[])
    adapter = OpenAIAgentsAdapter(
        agent=fake_agent,  # type: ignore[arg-type]
        session_factory=lambda sid: _TrackingSession(sid, fail=(sid == "cand-1")),
    )
    fake_result = _FakeResult(final_output="ok", new_items=[])
    with patch(
        "mutiny_openai_agents.adapter.Runner.run_sync", return_value=fake_result
    ):
        adapter.step("cand-1", "hi")
        adapter.step("cand-2", "hi")
        adapter.step("cand-3", "hi")

    adapter.close()
    assert closed_ids == ["cand-1", "cand-2", "cand-3"]
    assert adapter._sessions == {}
    # Idempotent second close
    adapter.close()
    assert closed_ids == ["cand-1", "cand-2", "cand-3"]
