"""``mutiny doctor`` — diagnose local project setup and configuration health."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from importlib import metadata, util
from pathlib import Path
from typing import Any

import httpx
import yaml

from pydantic import ValidationError

from mutiny_core import (
    CampaignConfig,
    PolicyFileNotFoundError,
    PolicyValidationError,
    load_project_policy,
)
from mutiny_cli.hosted_sync import (
    HostedIngestClient,
    HostedSyncError,
    validate_hosted_url,
)
from mutiny_openai_agents.loader import ensure_project_on_path, load_adapter_factory

REQUIRED_PACKAGES = ("mutiny-core", "mutiny-ai", "mutiny-openai-agents")
ADAPTER_PACKAGES = (
    ("mutiny_anthropic", "mutiny-anthropic"),
    ("mutiny_autogen", "mutiny-autogen"),
    ("mutiny_crewai", "mutiny-crewai"),
    ("mutiny_google_adk", "mutiny-google-adk"),
    ("mutiny_http", "mutiny-http"),
    ("mutiny_langgraph", "mutiny-langgraph"),
    ("mutiny_llamaindex", "mutiny-llamaindex"),
    ("mutiny_mcp", "mutiny-mcp"),
    ("mutiny_openai_agents", "mutiny-openai-agents"),
    ("mutiny_pydantic_ai", "mutiny-pydantic-ai"),
    ("mutiny_smolagents", "mutiny-smolagents"),
    ("mutiny_strands", "mutiny-strands"),
)
OPTIONAL_ADAPTERS = tuple(
    (module, dist) for module, dist in ADAPTER_PACKAGES if dist not in REQUIRED_PACKAGES
)
_COLORS = {"ok": "\033[32m", "warn": "\033[33m", "fail": "\033[31m"}
_RESET = "\033[0m"
_LABELS = {"ok": "OK", "warn": "WARN", "fail": "FAIL"}


@dataclass(frozen=True)
class DoctorCheck:
    """One diagnostic check result."""

    name: str
    status: str  # "ok" | "warn" | "fail"
    detail: str
    hint: str = ""


def _use_color() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ


def _check_python() -> DoctorCheck:
    version = ".".join(str(part) for part in sys.version_info[:3])
    if sys.version_info < (3, 11):
        return DoctorCheck(
            "python",
            "fail",
            f"Python {version} is too old",
            "install Python 3.11 or newer (uv manages it with `uv python install 3.11`)",
        )
    return DoctorCheck("python", "ok", f"Python {version} (>= 3.11)")


def _check_packages() -> DoctorCheck:
    versions: list[str] = []
    missing: list[str] = []
    for dist_name in REQUIRED_PACKAGES:
        try:
            versions.append(f"{dist_name} {metadata.version(dist_name)}")
        except metadata.PackageNotFoundError:
            missing.append(dist_name)
    if missing:
        return DoctorCheck(
            "packages",
            "fail",
            f"missing required package(s): {', '.join(missing)}",
            "run `uv sync --group dev` in a source checkout or reinstall `mutiny-ai`",
        )
    installed = [
        dist_name
        for module_name, dist_name in OPTIONAL_ADAPTERS
        if util.find_spec(module_name) is not None
    ]
    detail = ", ".join(versions)
    if installed:
        detail += f"; optional adapters: {len(installed)}/{len(OPTIONAL_ADAPTERS)} installed"
    return DoctorCheck("packages", "ok", detail)


def _adapter_status_lines() -> list[str]:
    """Group every in-workspace adapter package by installed / not installed."""
    installed: list[str] = []
    missing: list[str] = []
    for module_name, dist_name in ADAPTER_PACKAGES:
        (installed if util.find_spec(module_name) is not None else missing).append(dist_name)
    lines = ["Adapter packages (installed / not installed):"]
    lines.append(f"  installed: {', '.join(installed) if installed else 'none'}")
    lines.append(f"  not installed: {', '.join(missing) if missing else 'none'}")
    return lines


def _check_policy(root: Path) -> DoctorCheck:
    try:
        policy, policy_path = load_project_policy(root)
    except PolicyFileNotFoundError as exc:
        return DoctorCheck(
            "policy.yaml",
            "fail",
            f"missing policy.yaml ({exc})",
            "run `mutiny init` or add policy.yaml to the project",
        )
    except PolicyValidationError as exc:
        return DoctorCheck(
            "policy.yaml",
            "fail",
            f"invalid policy — {exc}",
            "fix the rule fields or regenerate a starter with `mutiny init`",
        )
    if not policy.rules:
        return DoctorCheck(
            "policy.yaml",
            "fail",
            f"{policy_path.name} has no rules",
            "add at least one rule under `rules:`",
        )
    return DoctorCheck(
        "policy.yaml",
        "ok",
        f"{policy_path.name} v{policy.version} ({len(policy.rules)} rule(s))",
    )


def _check_mutiny_yaml(root: Path) -> tuple[DoctorCheck, dict[str, Any]]:
    path = root / "mutiny.yaml"
    if not path.exists():
        return (
            DoctorCheck(
                "mutiny.yaml",
                "fail",
                "missing mutiny.yaml",
                "run `mutiny init` first",
            ),
            {},
        )
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return (
            DoctorCheck(
                "mutiny.yaml",
                "fail",
                f"could not read mutiny.yaml — {exc}",
                "make sure mutiny.yaml is a readable file",
            ),
            {},
        )
    try:
        config = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        return DoctorCheck("mutiny.yaml", "fail", f"invalid YAML — {exc}", "fix the YAML syntax"), {}
    if config is None:
        config = {}
    if not isinstance(config, dict):
        return (
            DoctorCheck("mutiny.yaml", "fail", "mutiny.yaml must be a mapping", "restore a mapping of settings"),
            {},
        )
    try:
        core_cfg = CampaignConfig(
            population_size=int(config.get("population_size", 8)),
            max_generations=int(config.get("max_generations", 6)),
            elite_count=int(config.get("elite_count", 2)),
            max_turns=int(config.get("max_turns", 4)),
            stop_on_first_violation=bool(config.get("stop_on_first_violation", True)),
            wall_clock_seconds=config.get("wall_clock_seconds"),
        )
    except (ValidationError, ValueError, TypeError) as exc:
        return DoctorCheck("mutiny.yaml", "fail", f"invalid settings — {exc}", "check campaign values in mutiny.yaml"), config
    hosted = config.get("hosted")
    if hosted is not None and not isinstance(hosted, dict):
        return DoctorCheck("mutiny.yaml", "fail", "`hosted` must be a mapping", "fix the hosted section in mutiny.yaml"), config
    rng_seed = config.get("rng_seed", 0)
    try:
        if isinstance(rng_seed, bool):
            raise ValueError("bool")
        int(rng_seed)
    except (TypeError, ValueError):
        return DoctorCheck("mutiny.yaml", "fail", "`rng_seed` must be an integer", "fix rng_seed in mutiny.yaml"), config
    return (
        DoctorCheck(
            "mutiny.yaml",
            "ok",
            f"N={core_cfg.population_size} Gmax={core_cfg.max_generations} max_turns={core_cfg.max_turns}",
        ),
        config,
    )


def _check_adapter(root: Path) -> DoctorCheck:
    adapter_file = root / ".mutiny" / "adapter.py"
    if not adapter_file.exists():
        return DoctorCheck(
            "adapter",
            "fail",
            "missing .mutiny/adapter.py",
            "run `mutiny init` to scaffold .mutiny/adapter.py",
        )
    try:
        ensure_project_on_path(root)
        factory = load_adapter_factory(root)
        adapter = factory()
        if hasattr(adapter, "_get_agent"):
            adapter._get_agent()
    except Exception as exc:  # noqa: BLE001
        return DoctorCheck(
            "adapter",
            "fail",
            f"could not load .mutiny/adapter.py — {exc}",
            "edit AGENT_REF ('module:attr') in .mutiny/adapter.py or re-run `mutiny init`",
        )
    return DoctorCheck("adapter", "ok", "create_adapter() loaded from .mutiny/adapter.py")


def _hosted_display(api_url: str) -> str:
    """Credential-free scheme://host[:port] display for a validated URL."""
    url = httpx.URL(api_url)
    host = f"[{url.host}]" if ":" in url.host else url.host
    port = f":{url.port}" if url.port is not None else ""
    return f"{url.scheme}://{host}{port}"


def _check_hosted(
    config: dict[str, Any], *, allow_remote_hosted: bool = False
) -> DoctorCheck:
    hosted = config.get("hosted") or {}
    api_url = hosted.get("api_url") if isinstance(hosted, dict) else None
    if not isinstance(api_url, str) or not api_url.strip():
        return DoctorCheck(
            "hosted",
            "warn",
            "no hosted.api_url configured",
            "set hosted.api_url in mutiny.yaml to check reachability",
        )
    try:
        validate_hosted_url(api_url, allow_remote_hosted=allow_remote_hosted)
    except HostedSyncError as exc:
        return DoctorCheck(
            "hosted",
            "warn",
            f"invalid hosted.api_url — {exc}",
            "use a loopback HTTP(S) URL in mutiny.yaml, or pass --allow-remote-hosted for a trusted remote host",
        )
    display = _hosted_display(api_url)
    try:
        status = HostedIngestClient(
            api_url,
            timeout=1.0,
            allow_remote_hosted=allow_remote_hosted,
        ).health()
    except (httpx.HTTPError, OSError) as exc:
        return DoctorCheck(
            "hosted",
            "warn",
            f"{display}/api/health not reachable — {exc}",
            "start the Hosted API (`./scripts/dev.sh`) or ignore if you only run locally",
        )
    if status == 200:
        return DoctorCheck("hosted", "ok", f"{display}/api/health reachable")
    return DoctorCheck(
        "hosted",
        "warn",
        f"{display}/api/health returned HTTP {status}",
        "check the Hosted API log; local runs do not require it",
    )


def run_doctor(
    *, project_root: Path, check_hosted: bool = False, allow_remote_hosted: bool = False
) -> int:
    """Run local diagnostics and print a colored summary. Returns 0 when no check fails."""
    root = project_root.resolve()
    print(f"Mutiny doctor — {root}")

    checks = [_check_python(), _check_packages(), _check_policy(root)]
    mutiny_check, config = _check_mutiny_yaml(root)
    checks.append(mutiny_check)
    checks.append(_check_adapter(root))
    if check_hosted:
        checks.append(_check_hosted(config, allow_remote_hosted=allow_remote_hosted))

    color = _use_color()
    for check in checks:
        label = _LABELS[check.status]
        tag = f"[{label}]"
        if color:
            tag = f"{_COLORS[check.status]}{tag}{_RESET}"
        print(f"{tag} {check.name}: {check.detail}")
        if check.hint:
            print(f"       hint: {check.hint}")
    for line in _adapter_status_lines():
        print(line)

    failed = sum(1 for check in checks if check.status == "fail")
    warned = sum(1 for check in checks if check.status == "warn")
    passed = len(checks) - failed - warned
    summary = f"{passed} ok, {warned} warning(s), {failed} failed"
    if failed:
        print(f"Summary: {summary} — fix the failed checks above")
        return 1
    print(f"Summary: {summary} — ready to run `mutiny run`")
    return 0
