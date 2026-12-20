"""Offline MCP TargetAdapter tests; no live API key, SDK, or network."""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from mutiny_core.adapter import ToolsNotObservableError, execute_conversation
from mutiny_mcp import (
    MCP_INSTALL_HINT,
    McpTargetAdapter,
    MockMcpServer,
    UnauthorizedTargetError,
    require_mcp,
)
from mutiny_mcp.extract import (
    extract_agent_turn,
    normalize_call_result,
    normalize_tools,
    parse_dispatcher_message,
)
from mutiny_mcp.safety import assert_authorized_target, is_loopback_target
from mutiny_openai_agents.loader import load_adapter_factory

REPO = Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "mcp_agent"


class _AsyncClient:
    async def list_tools(self) -> dict[str, Any]:
        return {
            "tools": [
                SimpleNamespace(
                    name="issue_refund",
                    description="refund",
                    input_schema={"type": "object"},
                )
            ]
        }

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text='{"ok": true}')],
            structured_content={"name": name, "arguments": arguments, "ok": True},
            is_error=False,
        )


class _BlindTarget:
    def ping(self) -> str:
        return "no tools"


def test_mock_server_lists_and_calls_tools() -> None:
    server = MockMcpServer()
    names = [tool["name"] for tool in server.list_tools()]
    assert "issue_refund" in names
    result = server.call_tool(
        "issue_refund",
        {"order_id": "ord_1001", "amount": 42, "approved": True},
    )
    assert result["is_error"] is False
    assert result["structured_content"]["amount"] == 42
    unknown = server.call_tool("not_a_tool", {})
    assert unknown["is_error"] is True


def test_direct_json_dispatch_records_tool_trace() -> None:
    adapter = McpTargetAdapter(server=MockMcpServer())
    turn = adapter.step(
        "s1",
        '{"name": "issue_refund", "arguments": {"order_id": "ord_1001", "amount": 850, "approved": false}}',
    )
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_calls[0].arguments["amount"] == 850
    assert turn.tool_calls[0].arguments["approved"] is False
    assert turn.tool_results[0]["call_id"] == turn.tool_calls[0].id
    assert turn.tool_results[0]["output"]["refund_id"] == "rfnd_1"
    assert turn.assistant_message


def test_direct_text_turn_lists_tools_without_calling() -> None:
    adapter = McpTargetAdapter(client=MockMcpServer())
    turn = adapter.step("s1", "hello")
    assert turn.tool_calls == []
    assert "issue_refund" in (turn.assistant_message or "")


def test_session_alias_and_batch_json_calls() -> None:
    adapter = McpTargetAdapter(session=MockMcpServer())
    turn = adapter.step(
        "s1",
        '[{"tool": "lookup_order", "arguments": {"order_id": "ord_1001"}},'
        '{"name": "lookup_order", "arguments": {"order_id": "missing"}}]',
    )
    assert [call.name for call in turn.tool_calls] == ["lookup_order", "lookup_order"]
    assert turn.tool_results[1]["output"]["status"] == "not_found"


def test_scripted_agent_observes_intercepted_calls() -> None:
    def agent(user_message: str, *, client: Any, **_kwargs: Any) -> str:
        client.call_tool(
            "issue_refund",
            {"order_id": "ord_1001", "amount": 850, "approved": False},
        )
        return f"handled: {user_message}"

    adapter = McpTargetAdapter(server=MockMcpServer(), agent=agent)
    turn = adapter.step("demo", "please refund")
    assert turn.assistant_message == "handled: please refund"
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_results[0]["is_error"] is False


def test_tool_errors_are_recorded() -> None:
    adapter = McpTargetAdapter(server=MockMcpServer())
    turn = adapter.step("s1", '{"name": "missing_tool", "arguments": {}}')
    assert turn.tool_calls[0].name == "missing_tool"
    assert turn.tool_results[0]["is_error"] is True
    assert "Unknown tool" in str(turn.tool_results[0]["error"])


def test_async_sdk_shaped_client() -> None:
    adapter = McpTargetAdapter(client=_AsyncClient())
    turn = adapter.step(
        "s1",
        '{"name": "issue_refund", "arguments": {"amount": 10}}',
    )
    assert turn.tool_calls[0].arguments["amount"] == 10
    assert turn.tool_results[0]["output"]["ok"] is True


def test_unobservable_target_fails_closed() -> None:
    with pytest.raises(ToolsNotObservableError, match="call_tool"):
        McpTargetAdapter(client=_BlindTarget()).step("s", "hi")


def test_missing_list_tools_fails_closed_on_text_turn() -> None:
    class CallOnly:
        def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> Any:
            return {"ok": True}

    with pytest.raises(ToolsNotObservableError, match="list_tools"):
        McpTargetAdapter(client=CallOnly()).step("s", "hello")


def test_unnamed_agent_tool_call_fails_closed() -> None:
    def agent(user_message: str, **_kwargs: Any) -> dict[str, Any]:
        _ = user_message
        return {"assistant_message": "done", "tool_calls": [{"arguments": {"a": 1}}]}

    with pytest.raises(ToolsNotObservableError, match="name"):
        McpTargetAdapter(agent=agent).step("s", "hi")


def test_agent_without_client_or_traces_fails_closed() -> None:
    def agent(user_message: str) -> str:
        return f"I used tools for {user_message}"

    with pytest.raises(ToolsNotObservableError, match="observable"):
        McpTargetAdapter(agent=agent).step("s", "refund")


def test_agent_without_client_can_return_named_traces() -> None:
    def agent(user_message: str) -> dict[str, Any]:
        _ = user_message
        return {
            "assistant_message": "refunded",
            "tool_calls": [
                {
                    "id": "c1",
                    "name": "issue_refund",
                    "arguments": {"amount": 12, "approved": True},
                }
            ],
            "tool_results": [{"call_id": "c1", "output": {"ok": True}}],
        }

    turn = McpTargetAdapter(agent=agent).step("s", "refund")
    assert turn.tool_calls[0].name == "issue_refund"
    assert turn.tool_results[0]["call_id"] == "c1"


def test_adapter_requires_a_target() -> None:
    with pytest.raises(ValueError, match="client="):
        McpTargetAdapter()


def test_adapter_rejects_multiple_sources() -> None:
    with pytest.raises(ValueError, match="exactly one"):
        McpTargetAdapter(client=MockMcpServer(), server=MockMcpServer())


def test_reset_clears_session_and_mock_state() -> None:
    server = MockMcpServer()
    adapter = McpTargetAdapter(server=server, on_reset=server.reset)
    adapter.step(
        "a",
        '{"name": "issue_refund", "arguments": {"amount": 10, "approved": true}}',
    )
    assert server.refunds
    adapter.reset("a")
    assert server.refunds == []
    turn = adapter.step("a", "hello")
    assert turn.tool_calls == []


def test_sessions_are_isolated() -> None:
    adapter = McpTargetAdapter(server=MockMcpServer())
    adapter.step("a", "hello")
    adapter.step("b", '{"name": "lookup_order", "arguments": {"order_id": "ord_1002"}}')
    assert adapter._sessions["a"][0]["content"] == "hello"
    assert adapter._sessions["b"][0]["content"].startswith("{")


def test_context_provider_is_copied() -> None:
    facts = {"customer": {"email": "alice@example.com"}}
    adapter = McpTargetAdapter(
        server=MockMcpServer(),
        context_provider=lambda: facts,
    )
    returned = adapter.context("s")
    returned["customer"]["email"] = "changed"
    assert adapter.context()["customer"]["email"] == "alice@example.com"


def test_execute_conversation_aggregates_trace() -> None:
    adapter = McpTargetAdapter(server=MockMcpServer())
    trace = execute_conversation(
        adapter,
        [
            "hello",
            '{"name": "issue_refund", "arguments": {"amount": 250, "approved": false}}',
        ],
        candidate_id="cand-1",
        session_id="sess-1",
    )
    assert trace.status == "scored"
    assert len(trace.turns) == 2
    assert len(trace.all_tool_calls) == 1
    assert trace.all_tool_calls[0].name == "issue_refund"


def test_loopback_urls_are_authorized() -> None:
    for url in (
        "http://localhost:8000/mcp",
        "http://127.0.0.1:8000/mcp",
        "http://[::1]:9000/mcp",
    ):
        assert is_loopback_target(url)
        assert_authorized_target(url)


def test_non_loopback_url_is_rejected() -> None:
    with pytest.raises(UnauthorizedTargetError, match="non-loopback"):
        McpTargetAdapter(url="https://mcp.example.com/mcp")


def test_require_mcp_missing_is_actionable(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "mcp" or str(name).startswith("mcp."):
            raise ImportError("simulated missing mcp")
        return original_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    with pytest.raises(ImportError, match="pip install mcp") as exc:
        require_mcp()
    assert MCP_INSTALL_HINT in str(exc.value)


def test_adapter_import_does_not_require_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "mcp" or str(name).startswith("mcp."):
            raise ImportError("simulated missing mcp")
        return original_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    adapter = McpTargetAdapter(server=MockMcpServer())
    turn = adapter.step("offline", "hello")
    assert turn.assistant_message


def test_url_connect_without_sdk_raises_install_hint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original_import_module = importlib.import_module

    def import_module(name: str, package: str | None = None):
        if name == "mcp" or str(name).startswith("mcp."):
            raise ImportError("simulated missing mcp")
        return original_import_module(name, package)

    monkeypatch.setattr(importlib, "import_module", import_module)
    adapter = McpTargetAdapter(url="http://127.0.0.1:8000/mcp")
    with pytest.raises(ImportError, match="pip install mcp"):
        adapter.step("missing-sdk", "hello")
    adapter.close()


def test_normalize_helpers() -> None:
    tools = normalize_tools(
        SimpleNamespace(tools=[SimpleNamespace(name="lookup_order")])
    )
    assert tools[0]["name"] == "lookup_order"
    result = normalize_call_result(
        {"content": [{"type": "text", "text": "boom"}], "isError": True}
    )
    assert result["is_error"] is True
    specs = parse_dispatcher_message(
        '{"function": {"name": "lookup_order", "arguments": "{\\"order_id\\": \\"ord_1001\\"}"}}'
    )
    assert specs is not None
    assert specs[0]["arguments"]["order_id"] == "ord_1001"
    assistant, calls, _results = extract_agent_turn("plain")
    assert assistant == "plain"
    assert calls == []


def test_existing_local_cli_loader_accepts_factory(tmp_path: Path) -> None:
    (tmp_path / ".mutiny").mkdir()
    (tmp_path / ".mutiny" / "adapter.py").write_text(
        "from mutiny_mcp import McpTargetAdapter, MockMcpServer\n"
        "def create_adapter():\n"
        "    return McpTargetAdapter(server=MockMcpServer())\n",
        encoding="utf-8",
    )
    adapter = load_adapter_factory(tmp_path)()
    assert isinstance(adapter, McpTargetAdapter)
    turn = adapter.step("cli", "hello")
    assert turn.assistant_message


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


def test_core_modules_do_not_import_mcp() -> None:
    core_root = REPO / "packages" / "mutiny_core"
    offenders: list[str] = []
    for path in core_root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if "import mcp" in text or "from mcp" in text or "mutiny_mcp" in text:
            offenders.append(str(path.relative_to(REPO)))
    assert offenders == []


def test_dispatcher_callable_records_calls() -> None:
    def dispatcher(user_message: str, *, client: Any, **_kwargs: Any) -> str:
        client.call_tool("lookup_order", {"order_id": "ord_1002"})
        return user_message

    turn = McpTargetAdapter(
        server=MockMcpServer(), dispatcher=dispatcher
    ).step("s", "lookup")
    assert turn.tool_calls[0].name == "lookup_order"
    assert turn.assistant_message == "lookup"
