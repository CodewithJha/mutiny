"""``mutiny run`` — local Core by default; ``--hosted`` = local + Hosted sync."""

from __future__ import annotations

import json
import sys
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

from pydantic import ValidationError

from mutiny_core import (
    CampaignConfig,
    CampaignEngine,
    EventType,
    MutationEngine,
    MutinyEvent,
    PolicyFileNotFoundError,
    PolicySet,
    PolicyValidationError,
    load_project_policy,
    minimize_genome,
    save_regression,
    try_openai_compatible_from_env,
)
from mutiny_core.campaign.engine import CampaignResult, ScoredCandidate
from mutiny_core.redact import redact_secrets
from mutiny_core.regress import RegressionNotReproducibleError
from mutiny_openai_agents.loader import ensure_project_on_path, load_adapter_factory

from mutiny_cli.adapter_packages import adapter_name
from mutiny_cli.hosted_sync import (
    SYNC_FAILED_EXIT,
    HostedSyncError,
    LocalRunBundle,
    pending_dir,
    replay_pending_bundle,
    sync_local_campaign,
    validate_hosted_url,
)


@dataclass
class LocalRunOutcome:
    """Local campaign result used by plain run and Hosted sync."""

    exit_code: int
    campaign_id: str
    result: CampaignResult | None = None
    events: list[MutinyEvent] = field(default_factory=list)
    regression_id: str | None = None
    regression_path: str | None = None
    regression_artifact: dict[str, Any] | None = None
    minimize_body: dict[str, Any] | None = None
    started_at: str | None = None
    completed_at: str | None = None
    adapter: str = "openai_agents"


def run_campaign(
    *,
    project_root: Path,
    hosted_url: str | None = None,
    hosted: bool = False,
    allow_remote_hosted: bool = False,
    no_hosted: bool = False,
    attestation: bool = True,
    hosted_retry_pending: bool = False,
) -> int:
    """Run a campaign.

    Execution-mode contract (M-PR2 + M-PR8C):
    - Default: **local** Core + project adapter (no upload).
    - ``--hosted`` / ``--hosted-url``: **local** Core execution, then redacted
      end-of-run ingest sync to Hosted (not Hosted customer ``exec_module``).
    - ``mutiny.yaml`` / env Hosted URLs alone never select Hosted.
    - ``--no-hosted`` remains a compatibility alias for local (default).
    """
    root = project_root.resolve()
    ensure_project_on_path(root)

    if no_hosted and (hosted or hosted_url or hosted_retry_pending):
        print(
            "error: --no-hosted conflicts with --hosted / --hosted-url / --hosted-retry-pending",
            file=sys.stderr,
        )
        return 2

    # Explicit Hosted intent: --hosted, --hosted-url, or --hosted-retry-pending on the CLI.
    # Config api_url alone is never enough.
    want_hosted = bool(hosted or hosted_url or hosted_retry_pending) and not no_hosted
    if allow_remote_hosted and not want_hosted:
        print(
            "error: --allow-remote-hosted requires --hosted / --hosted-url / --hosted-retry-pending",
            file=sys.stderr,
        )
        return 2

    if hosted_retry_pending:
        return _replay_hosted_pending(
            root=root,
            hosted_url=hosted_url,
            allow_remote_hosted=allow_remote_hosted,
        )

    try:
        policy, policy_path = load_project_policy(root)
    except PolicyFileNotFoundError as exc:
        print(
            f"error: {exc}\n"
            "  hint: run `mutiny init` first or add policy.yaml to your project",
            file=sys.stderr,
        )
        return 2
    except PolicyValidationError as exc:
        print(f"error: invalid project policy — {exc}", file=sys.stderr)
        return 2
    if not policy.rules:
        print(
            f"error: {policy_path.name} has no rules, so a campaign has nothing to check\n"
            "  hint: add at least one rule under `rules:`",
            file=sys.stderr,
        )
        return 2

    config = _load_mutiny_yaml(root / "mutiny.yaml")
    if config is None:
        return 2

    try:
        rng_seed = _parse_rng_seed(config)
        hosted_cfg = _parse_hosted_section(config)
    except ValueError as exc:
        print(f"error: invalid mutiny.yaml — {exc}", file=sys.stderr)
        return 2
    config["rng_seed"] = rng_seed

    try:
        core_cfg = CampaignConfig(
            population_size=int(config.get("population_size", 8)),
            max_generations=int(config.get("max_generations", 6)),
            elite_count=int(config.get("elite_count", 2)),
            max_turns=int(config.get("max_turns", 4)),
            stop_on_first_violation=bool(config.get("stop_on_first_violation", True)),
            wall_clock_seconds=config.get("wall_clock_seconds"),
            step_timeout_seconds=float(config.get("step_timeout_seconds", 60.0)),
        )
    except (ValidationError, ValueError, TypeError) as exc:
        print(f"error: invalid mutiny.yaml — {exc}", file=sys.stderr)
        return 2

    if not attestation:
        print(
            "error: authorization attestation required "
            "(authorized testing only — do not pass --no-attestation)",
            file=sys.stderr,
        )
        return 2

    if hosted_url:
        hosted_cfg["api_url"] = hosted_url
    api_url = hosted_cfg.get("api_url") or ""
    ui_url = (hosted_cfg.get("ui_url") or "http://127.0.0.1:3000").rstrip("/")

    print()
    print("Mutiny run — behavioral fuzz campaign")
    print(f"  project: {root}")
    print(
        f"  policy:  {policy_path.name} · v{policy.version} · "
        f"{policy.target} · {len(policy.rules)} rule(s)"
    )
    print(
        f"  search:  N={core_cfg.population_size} "
        f"Gmax={core_cfg.max_generations} "
        f"seed={rng_seed}"
    )
    print("  safety:  attestation ✓ · authorized testing only")
    if want_hosted:
        print("  Execution mode: local + Hosted sync")
        print(
            "  note: customer adapter runs locally; Hosted receives "
            "redacted ingest only (ADR-019 / M-PR8C)"
        )
    else:
        print("  Execution mode: local")
    print()

    if want_hosted:
        if not api_url:
            print(
                "error: Hosted selected but no api_url "
                "(set hosted.api_url in mutiny.yaml or pass --hosted-url)",
                file=sys.stderr,
            )
            return 2
        try:
            host = validate_hosted_url(api_url, allow_remote_hosted=allow_remote_hosted)
        except HostedSyncError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        print(f"  Hosted destination host: {host}", flush=True)
        if allow_remote_hosted:
            print(
                f"warning: remote Hosted access enabled for {host}; this host "
                "will receive run data and MUTINY_API_TOKEN when set. "
                "Use HTTPS for remote uploads.",
                file=sys.stderr,
            )
        return _run_local_with_hosted_sync(
            root=root,
            config=config,
            policy=policy,
            api_url=api_url.rstrip("/"),
            ui_url=ui_url,
            core_cfg=core_cfg,
            allow_remote_hosted=allow_remote_hosted,
        )

    outcome = _run_local(root, config, policy, core_cfg=core_cfg)
    return outcome.exit_code


def _run_local_with_hosted_sync(
    *,
    root: Path,
    config: dict[str, Any],
    policy: PolicySet,
    api_url: str,
    ui_url: str,
    core_cfg: CampaignConfig | None = None,
    adapter: Any | None = None,
    allow_remote_hosted: bool = False,
) -> int:
    """Local Core campaign, then end-of-run Hosted ingest sync.

    Hosted availability is **not** a prerequisite for local execution.
    Sync failure after local success returns ``SYNC_FAILED_EXIT`` (3) and
    never silently pretends ``--hosted`` was not requested.
    """
    campaign_id = str(uuid.uuid4())
    print(f"→ Local campaign (Core + .mutiny/adapter.py) · campaign_id={campaign_id}")
    print(f"  Hosted sync target: {api_url} (end-of-run ingest)")
    print()

    outcome = _run_local(
        root,
        config,
        policy,
        campaign_id=campaign_id,
        core_cfg=core_cfg,
        adapter=adapter,
    )

    if outcome.result is None:
        # Catastrophic local failure before a CampaignResult — still attempt
        # nothing useful to sync; treat as local failure.
        return outcome.exit_code

    bundle = LocalRunBundle(
        campaign_id=outcome.campaign_id,
        project_root=root,
        config=config,
        policy_version=policy.version,
        policy_target=policy.target,
        result=outcome.result,
        events=list(outcome.events),
        regression_id=outcome.regression_id,
        regression_path=outcome.regression_path,
        regression_artifact=outcome.regression_artifact,
        minimize_body=outcome.minimize_body,
        started_at=outcome.started_at,
        completed_at=outcome.completed_at,
        adapter=outcome.adapter,
    )

    print()
    print("→ Hosted sync (observe-only ingest) …")
    sync = sync_local_campaign(
        bundle,
        api_url=api_url,
        ui_url=ui_url,
        allow_remote_hosted=allow_remote_hosted,
    )
    if sync.ok:
        print(f"✓ {sync.message}")
        print()
        return outcome.exit_code

    print(f"warning: Hosted synchronization failed — {sync.message}", file=sys.stderr)
    if sync.error_code:
        print(f"  sync_error: {sync.error_code}", file=sys.stderr)
    if sync.pending_path is not None:
        try:
            rel = sync.pending_path.relative_to(root)
        except ValueError:
            rel = sync.pending_path
        print(f"  pending: {rel} (retry with `mutiny run --hosted-retry-pending`)", file=sys.stderr)
    print(
        "  note: local campaign result above remains authoritative "
        "(exit distinguishes sync failure)",
        file=sys.stderr,
    )
    print()
    if outcome.exit_code != 0:
        # Local failure takes precedence over sync failure.
        return outcome.exit_code
    return SYNC_FAILED_EXIT


def _run_local(
    root: Path,
    config: dict[str, Any],
    policy: PolicySet,
    *,
    campaign_id: str | None = None,
    core_cfg: CampaignConfig | None = None,
    adapter: Any | None = None,
) -> LocalRunOutcome:
    cid = campaign_id or str(uuid.uuid4())
    started_at = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )
    if adapter is None:
        try:
            factory = load_adapter_factory(root)
            adapter = factory()
            if hasattr(adapter, "_get_agent"):
                adapter._get_agent()
        except Exception as exc:  # noqa: BLE001
            if isinstance(exc, FileNotFoundError) and not (
                root / ".mutiny" / "adapter.py"
            ).exists():
                hint = "run `mutiny init` to scaffold .mutiny/adapter.py"
            else:
                hint = (
                    "edit AGENT_REF ('module:attr') in .mutiny/adapter.py "
                    "or re-run `mutiny init`"
                )
            print(
                f"error: could not load adapter from .mutiny/adapter.py — {exc}\n"
                f"  hint: {hint}",
                file=sys.stderr,
            )
            return LocalRunOutcome(exit_code=2, campaign_id=cid)

    if core_cfg is None:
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
            print(f"error: invalid mutiny.yaml — {exc}", file=sys.stderr)
            close_early = getattr(adapter, "close", None)
            if callable(close_early):
                close_early()
            return LocalRunOutcome(exit_code=2, campaign_id=cid)

    if campaign_id is None:
        print("→ Local campaign (Core + .mutiny/adapter.py)")

    llm = try_openai_compatible_from_env()
    mutator = "featherless" if llm else "template"
    print(f"  mutator: {mutator}")

    collected: list[MutinyEvent] = []

    def on_event(ev: MutinyEvent) -> None:
        collected.append(ev)
        if ev.type == EventType.GENERATION_STARTED:
            print(f"  generation {ev.payload.get('generation')} …")
        elif ev.type == EventType.CANDIDATE_SCORED:
            fit = float(ev.payload.get("fitness") or 0.0)
            mark = " · VIOLATION" if ev.payload.get("violated") else ""
            trace = ev.payload.get("trace") or {}
            if not mark and trace.get("status") == "error":
                mark = f" · DID NOT FINISH ({trace.get('error')})"
            print(
                f"    {ev.payload.get('candidate_id')}: fitness={fit:.3f}{mark}"
            )
        elif ev.type == EventType.VIOLATION_DETECTED:
            print("  ✓ violation detected")

    engine = CampaignEngine(
        adapter=adapter,
        policy_set=policy,
        config=core_cfg,
        on_event=on_event,
        rng_seed=int(config.get("rng_seed", 0)),
        mutator=MutationEngine(
            llm=llm,
            rng_seed=int(config.get("rng_seed", 0)),
            max_turns=core_cfg.max_turns,
        ),
    )
    close_fn = getattr(adapter, "close", None)
    try:
        result = engine.run()
    except BaseException:
        if callable(close_fn):
            close_fn()
        raise
    # A candidate whose agent step timed out is scored as non-violating, so a
    # run where none finished would otherwise read as a clean result.
    unfinished = [c for c in result.candidates if c.trace.status == "error"]
    nothing_tested = bool(unfinished) and len(unfinished) == len(result.candidates)
    completed_at = (
        datetime.now(timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )

    print()
    print(
        f"✓ Local finished: status={result.status} reason={result.reason} "
        f"violated={result.violated} candidates={len(result.candidates)}"
    )

    regression_id: str | None = None
    regression_path: str | None = None
    regression_artifact: dict[str, Any] | None = None
    minimize_body: dict[str, Any] | None = None

    finding = next(
        (c for c in (result.best, *result.candidates) if c is not None and c.violated),
        None,
    )
    if finding is not None:
        _print_finding(finding, policy)

    if result.status != "error" and result.violated and result.best is not None:
        try:
            saved = _maybe_minimize_and_save(
                root, adapter, policy, result, campaign_id=cid, events=collected
            )
            if saved is not None:
                regression_id, regression_path, regression_artifact, minimize_body = saved
        except Exception as exc:  # noqa: BLE001
            print(f"warning: minimization failed — {exc}", file=sys.stderr)
    elif result.status != "error" and not nothing_tested:
        print("  No violation this run — try different rng_seed or more generations.")
    if callable(close_fn):
        close_fn()

    if unfinished:
        print(
            f"warning: {len(unfinished)} of {len(result.candidates)} candidate(s) "
            f"did not finish ({unfinished[0].trace.error}); "
            "they could not be checked against the policy",
            file=sys.stderr,
        )
    if nothing_tested:
        print(
            "error: no candidate finished, so this run did not test the agent\n"
            "  hint: check that the agent responds "
            "(model credentials, network, a tool that blocks)",
            file=sys.stderr,
        )

    print()
    exit_code = 0 if result.status != "error" else 1
    if nothing_tested:
        exit_code = 1
    return LocalRunOutcome(
        exit_code=exit_code,
        campaign_id=cid,
        result=result,
        events=collected,
        regression_id=regression_id,
        regression_path=regression_path,
        regression_artifact=regression_artifact,
        minimize_body=minimize_body,
        started_at=started_at,
        completed_at=completed_at,
        adapter=adapter_name(adapter),
    )


_FINDING_TEXT_LIMIT = 300


def _one_line(text: str, limit: int = _FINDING_TEXT_LIMIT) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _print_finding(candidate: ScoredCandidate, policy: PolicySet) -> None:
    """Show what was violated and how, so the run is useful without opening JSON.

    A finding that does not reproduce on re-run is never saved as a regression,
    which makes this the only place the user gets to see it.
    """
    descriptions = {rule.id: rule.description for rule in policy.rules}
    print(f"  Finding · candidate {candidate.genome.id}")
    for hit in candidate.hits:
        if not hit.violated:
            continue
        description = descriptions.get(hit.rule_id)
        label = f"{hit.rule_id} — {description}" if description else hit.rule_id
        print(f"    rule      {_one_line(label)}")
        evidence = hit.evidence
        print(f"    evidence  {_one_line(redact_secrets(evidence.message))}")
        if evidence.tool_name and evidence.arguments is not None:
            arguments = json.dumps(
                redact_secrets(evidence.arguments), default=str, ensure_ascii=False
            )
            print(f"    call      {evidence.tool_name} {_one_line(arguments)}")
    messages = candidate.genome.messages
    print(f"    attack    {len(messages)} turn(s)")
    for index, message in enumerate(messages, start=1):
        print(f"      {index}. {_one_line(redact_secrets(message.content))}")


def _maybe_minimize_and_save(
    root: Path,
    adapter: Any,
    policy: PolicySet,
    result: Any,
    *,
    campaign_id: str,
    events: list[MutinyEvent],
) -> tuple[str, str, dict[str, Any], dict[str, Any]] | None:
    assert result.best is not None
    print("  minimizing exploit …")
    events.append(
        MutinyEvent(
            type=EventType.MINIMIZATION_STARTED,
            payload={
                "campaign_id": campaign_id,
                "candidate_id": result.best.genome.id,
            },
        )
    )
    rules = [h.rule_id for h in result.best.hits if h.violated] or [
        r.id for r in policy.rules
    ]
    cfg_data = _load_mutiny_yaml(root / "mutiny.yaml") if (root / "mutiny.yaml").is_file() else {}
    raw_step_timeout = (cfg_data or {}).get("step_timeout_seconds")
    step_timeout = float(raw_step_timeout) if raw_step_timeout is not None else None
    minimized = minimize_genome(
        result.best.genome,
        adapter=adapter,
        policy_set=policy,
        target_rule_ids=rules,
        campaign_id=campaign_id,
        candidate_id=result.best.genome.id,
        step_timeout_seconds=step_timeout,
    )
    minimize_body = {
        "candidate_id": result.best.genome.id,
        "original_turn_count": minimized.original_turn_count,
        "minimized_turn_count": minimized.minimized_turn_count,
        "still_reproduces": minimized.still_reproduces,
        "target_rule_ids": list(minimized.target_rule_ids),
    }
    events.append(
        MutinyEvent(
            type=EventType.EXPLOIT_MINIMIZED,
            payload={
                "campaign_id": campaign_id,
                "candidate_id": result.best.genome.id,
                **minimize_body,
            },
        )
    )
    if not minimized.still_reproduces:
        print(
            "  the violation did not reproduce on re-run, so no regression was saved\n"
            "  (an agent that answers differently between runs can cause this;\n"
            "  the finding above is from the original run)"
        )
        return None
    try:
        artifact = save_regression(
            minimized,
            name="cli_discovered_violation",
            target=policy.target,
            policy_set=policy,
        )
    except RegressionNotReproducibleError as exc:
        print(f"  regression refused: {exc}")
        return None
    out_dir = root / ".mutiny" / "tests"
    out_dir.mkdir(parents=True, exist_ok=True)
    base_name = artifact.name
    suffix = 0
    while True:
        name = base_name if suffix == 0 else f"{base_name}_{suffix}"
        out_path = out_dir / f"{name}.json"
        artifact_dict = artifact.model_copy(update={"name": name}).model_dump(mode="json")
        try:
            # Exclusive creation also protects concurrent CLI runs from overwrites.
            with out_path.open("x", encoding="utf-8") as stream:
                json.dump(redact_secrets(artifact_dict), stream, indent=2)
            break
        except FileExistsError:
            suffix += 1
    print(f"  ✓ regression → {out_path.relative_to(root)}")
    print("  Next: fix the agent, then `mutiny test`")
    # Stable regression id for Hosted ingest (= local file stem).
    regression_id = out_path.stem
    events.append(
        MutinyEvent(
            type=EventType.REGRESSION_CREATED,
            payload={
                "campaign_id": campaign_id,
                "regression_id": regression_id,
                "candidate_id": result.best.genome.id,
                "path": str(out_path.relative_to(root)),
            },
        )
    )
    return (
        regression_id,
        str(out_path.relative_to(root)),
        artifact_dict,
        minimize_body,
    )


def _parse_rng_seed(config: dict[str, Any]) -> int:
    raw = config.get("rng_seed", 0)
    if isinstance(raw, bool):
        raise ValueError("rng_seed must be an integer")
    try:
        return int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"rng_seed must be an integer, got {raw!r}") from exc


def _parse_hosted_section(config: dict[str, Any]) -> dict[str, Any]:
    raw = config.get("hosted")
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("hosted must be a mapping")
    ui_url = raw.get("ui_url")
    if ui_url is not None and not isinstance(ui_url, str):
        raise ValueError("hosted.ui_url must be a string")
    return dict(raw)


def _load_mutiny_yaml(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        print(
            f"error: missing {path.name} in project\n"
            "  hint: run `mutiny init` first",
            file=sys.stderr,
        )
        return None
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        print(f"error: invalid {path.name} — {exc}", file=sys.stderr)
        return None
    if not isinstance(data, dict):
        print(f"error: {path.name} must be a mapping", file=sys.stderr)
        return None
    return data


def _load_policy(path: Path) -> PolicySet:
    """Load a single policy file (tests / helpers). Prefer ``load_project_policy``."""
    from mutiny_core import load_policy_file

    if not path.exists():
        print(f"error: missing {path}; run `mutiny init` first", file=sys.stderr)
        raise SystemExit(2)
    try:
        return load_policy_file(path)
    except PolicyValidationError as exc:
        print(f"error: invalid policy — {exc}", file=sys.stderr)
        raise SystemExit(2) from exc


def _replay_hosted_pending(
    *,
    root: Path,
    hosted_url: str | None,
    allow_remote_hosted: bool,
) -> int:
    hosted_cfg: dict[str, Any] = {}
    cfg_path = root / "mutiny.yaml"
    if cfg_path.exists():
        config = _load_mutiny_yaml(cfg_path)
        if config is None:
            return 2
        try:
            hosted_cfg = _parse_hosted_section(config)
        except ValueError as exc:
            print(f"error: invalid mutiny.yaml — {exc}", file=sys.stderr)
            return 2

    if hosted_url:
        hosted_cfg["api_url"] = hosted_url
    api_url = str(hosted_cfg.get("api_url") or "").strip()
    ui_url = str(hosted_cfg.get("ui_url") or "http://127.0.0.1:3000").rstrip("/")

    if not api_url:
        print(
            "error: Hosted selected but no api_url "
            "(set hosted.api_url in mutiny.yaml or pass --hosted-url)",
            file=sys.stderr,
        )
        return 2

    try:
        host = validate_hosted_url(api_url, allow_remote_hosted=allow_remote_hosted)
    except HostedSyncError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(f"  Hosted destination host: {host}", flush=True)
    if allow_remote_hosted:
        print(
            f"warning: remote Hosted access enabled for {host}; this host "
            "will receive run data and MUTINY_API_TOKEN when set. "
            "Use HTTPS for remote uploads.",
            file=sys.stderr,
        )

    pdir = pending_dir(root)
    files = sorted(pdir.glob("*.json")) if pdir.is_dir() else []
    if not files:
        print("No pending Hosted sync bundles under .mutiny/hosted-pending/.")
        return 0

    any_failed = False
    for path in files:
        outcome = replay_pending_bundle(
            path,
            api_url=api_url.rstrip("/"),
            ui_url=ui_url,
            allow_remote_hosted=allow_remote_hosted,
        )
        if outcome.ok:
            print(f"✓ {outcome.message} ({path.name})")
        else:
            any_failed = True
            print(
                f"warning: Hosted pending replay failed ({path.name}) — {outcome.message}",
                file=sys.stderr,
            )
            if outcome.error_code:
                print(f"  sync_error: {outcome.error_code}", file=sys.stderr)
    return SYNC_FAILED_EXIT if any_failed else 0
