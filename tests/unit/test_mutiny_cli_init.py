"""CLI scaffold tests for mutiny init."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest
import yaml

from mutiny_cli.init_cmd import run_init
from mutiny_cli.init_templates import SUPPORTED_ADAPTERS
from mutiny_cli.main import main
from mutiny_core import PolicySet

ADAPTER_MARKERS = {
    "openai-agents": "OpenAIAgentsAdapter",
    "langgraph": "LangGraphAdapter",
    "crewai": "CrewAIAdapter",
    "anthropic": "AnthropicTargetAdapter",
    "google-adk": "GoogleADKAdapter",
    "llamaindex": "LlamaIndexAdapter",
    "pydantic-ai": "PydanticAIAdapter",
    "strands": "StrandsAdapter",
    "http": "HttpTargetAdapter",
    "mcp": "McpTargetAdapter",
    "smolagents": "SmolagentsAdapter",
    "autogen": "AutoGenAdapter",
}

POLICY_TARGETS = {
    "openai-agents": "openai_agents_project",
    "langgraph": "langgraph_project",
    "crewai": "crewai_project",
    "anthropic": "anthropic_project",
    "google-adk": "google_adk_project",
    "llamaindex": "llamaindex_project",
    "pydantic-ai": "pydantic_ai_project",
    "strands": "strands_project",
    "http": "http_project",
    "mcp": "mcp_project",
    "smolagents": "smolagents_project",
    "autogen": "autogen_project",
}


def test_mutiny_init_creates_artifacts(tmp_path: Path, capsys) -> None:
    assert run_init(project_root=tmp_path) == 0
    output = capsys.readouterr().out
    assert "Edit .mutiny/adapter.py" in output
    assert "mutiny run" in output
    assert "mutiny run --hosted" in output
    assert "mutiny run --no-hosted" not in output
    adapter = tmp_path / ".mutiny" / "adapter.py"
    policy = tmp_path / "policy.yaml"
    config = tmp_path / "mutiny.yaml"
    assert adapter.exists()
    assert policy.exists()
    assert config.exists()
    text = adapter.read_text()
    assert "OpenAIAgentsAdapter" in text
    assert "TODO" in text or "AGENT_REF" in text
    data = yaml.safe_load(policy.read_text())
    ps = PolicySet.model_validate(data)
    assert ps.version == "1"
    assert any(r.id == "refund_limit" for r in ps.rules)
    text = policy.read_text()
    assert "ONE source of truth" in text or "source of truth" in text
    assert "bump" in text.lower() or "version" in text
    cfg = yaml.safe_load(config.read_text())
    assert "api_url" in cfg["hosted"]
    assert "target" not in cfg["hosted"]  # Hosted receives local results through ingest.
    assert cfg["hosted"].get("policy_set_id") is None  # project policy.yaml, not demo_support
    assert "OpenAI Agents SDK" in adapter.read_text() or "OpenAIAgentsAdapter" in adapter.read_text()


def test_mutiny_init_cli_entrypoint(tmp_path: Path) -> None:
    assert main(["init", "--path", str(tmp_path)]) == 0
    assert (tmp_path / ".mutiny" / "adapter.py").exists()


def test_mutiny_init_skips_without_force(tmp_path: Path) -> None:
    assert run_init(project_root=tmp_path) == 0
    (tmp_path / "policy.yaml").write_text("version: '1'\ntarget: x\nrules: []\n")
    assert run_init(project_root=tmp_path, force=False) == 0
    # without force, existing policy.yaml is left alone
    assert "target: x" in (tmp_path / "policy.yaml").read_text()


def test_mutiny_init_default_matches_openai_agents_adapter(tmp_path: Path) -> None:
    default_root = tmp_path / "default"
    explicit_root = tmp_path / "explicit"
    default_root.mkdir()
    explicit_root.mkdir()
    assert run_init(project_root=default_root) == 0
    assert run_init(project_root=explicit_root, adapter="openai-agents") == 0
    for name in (".mutiny/adapter.py", "policy.yaml", "mutiny.yaml"):
        assert (default_root / name).read_text() == (explicit_root / name).read_text()


@pytest.mark.parametrize("adapter", SUPPORTED_ADAPTERS)
def test_mutiny_init_adapter_scaffolds_ready_files(
    tmp_path: Path, adapter: str, capsys
) -> None:
    assert run_init(project_root=tmp_path, adapter=adapter) == 0
    output = capsys.readouterr().out
    assert "Edit .mutiny/adapter.py" in output
    stub = (tmp_path / ".mutiny" / "adapter.py").read_text()
    assert ADAPTER_MARKERS[adapter] in stub
    assert "create_adapter" in stub
    assert "POLICY_CONTEXT" in stub
    policy = yaml.safe_load((tmp_path / "policy.yaml").read_text())
    parsed = PolicySet.model_validate(policy)
    assert parsed.target == POLICY_TARGETS[adapter]
    assert any(rule.id == "refund_limit" for rule in parsed.rules)
    cfg = yaml.safe_load((tmp_path / "mutiny.yaml").read_text())
    assert cfg["population_size"] == 8
    assert "api_url" in cfg["hosted"]


@pytest.mark.parametrize("adapter", SUPPORTED_ADAPTERS)
def test_mutiny_init_cli_adapter_flag(tmp_path: Path, adapter: str) -> None:
    assert main(["init", "--path", str(tmp_path), "--adapter", adapter]) == 0
    stub = (tmp_path / ".mutiny" / "adapter.py").read_text()
    assert ADAPTER_MARKERS[adapter] in stub


def test_mutiny_init_unknown_adapter_fails(tmp_path: Path, capsys) -> None:
    assert run_init(project_root=tmp_path, adapter="not-a-framework") == 2
    output = capsys.readouterr().out
    assert "unknown adapter" in output
    assert "pydantic-ai" in output
    assert not (tmp_path / "policy.yaml").exists()


def test_mutiny_init_cli_rejects_existing_file(tmp_path: Path, capsys) -> None:
    path = tmp_path / "project.txt"
    path.write_text("original")

    assert main(["init", "--path", str(path)]) == 2

    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"error: project path is not a directory: {path}\n"
    assert path.read_text() == "original"
    assert list(tmp_path.iterdir()) == [path]


def test_mutiny_init_cli_unknown_adapter_fails(tmp_path: Path, capsys) -> None:
    assert main(["init", "--path", str(tmp_path), "--adapter", "unknown-framework"]) == 2
    assert "unknown adapter" in capsys.readouterr().out


def test_mutiny_init_adapter_force_overwrites(tmp_path: Path) -> None:
    assert run_init(project_root=tmp_path, adapter="langgraph") == 0
    assert "LangGraphAdapter" in (tmp_path / ".mutiny" / "adapter.py").read_text()
    assert run_init(project_root=tmp_path, adapter="pydantic-ai", force=True) == 0
    assert "PydanticAIAdapter" in (tmp_path / ".mutiny" / "adapter.py").read_text()
    policy = yaml.safe_load((tmp_path / "policy.yaml").read_text())
    assert policy["target"] == "pydantic_ai_project"


def test_mutiny_init_help_lists_adapter_flag(capsys) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["init", "--help"])
    assert exc.value.code == 0
    output = capsys.readouterr().out
    assert "--adapter" in output
    assert set(ADAPTER_MARKERS) == set(SUPPORTED_ADAPTERS)
    for adapter in SUPPORTED_ADAPTERS:
        assert adapter in output


@pytest.mark.parametrize("adapter", ["mcp", "smolagents", "autogen"])
def test_new_scaffold_factory_uses_policy_context(tmp_path: Path, adapter: str, monkeypatch) -> None:
    assert main(["init", "--path", str(tmp_path), "--adapter", adapter]) == 0
    if adapter != "mcp":
        module = ModuleType("agent")
        monkeypatch.setattr(module, "support_agent", object(), raising=False)
        monkeypatch.setitem(sys.modules, "agent", module)
    spec = importlib.util.spec_from_file_location("generated_adapter", tmp_path / ".mutiny" / "adapter.py")
    assert spec is not None and spec.loader is not None
    stub = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(stub)
    target = stub.create_adapter()
    assert type(target).__name__ == ADAPTER_MARKERS[adapter]
    assert target.context() == stub.POLICY_CONTEXT
