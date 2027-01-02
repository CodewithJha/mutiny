"""CLI entrypoint: ``mutiny init`` / ``mutiny run`` / ``mutiny test`` / ``mutiny diff`` / ``mutiny doctor`` / ``mutiny db``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mutiny_cli.init_templates import DEFAULT_ADAPTER, SUPPORTED_ADAPTERS


def get_version() -> str:
    """Return installed mutiny-ai version, or a fallback if not installed."""
    try:
        from importlib.metadata import PackageNotFoundError, version

        return version("mutiny-ai")
    except (PackageNotFoundError, ImportError):
        return "0.2.0 (source)"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mutiny",
        description=(
            "Mutiny — behavioral fuzz-testing engine for AI agents. "
            "Commands: init, run, test, doctor, db, diff."
        ),
    )
    parser.add_argument(
        "--version",
        "-V",
        action="version",
        version=f"%(prog)s {get_version()}",
        help="Show program's version number and exit.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    from mutiny_cli.db_cmd import add_db_parser

    add_db_parser(sub)

    init_p = sub.add_parser(
        "init",
        help="Scaffold .mutiny/adapter.py, policy.yaml, mutiny.yaml",
    )
    init_p.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        help="Project root (default: cwd)",
    )
    init_p.add_argument(
        "--force",
        action="store_true",
        help="Overwrite existing scaffold files",
    )
    init_p.add_argument(
        "--adapter",
        default=None,
        metavar="NAME",
        help="Adapter stub to scaffold: " + ", ".join(
            f"{name} (default)" if name == DEFAULT_ADAPTER else name
            for name in SUPPORTED_ADAPTERS
        ),
    )

    run_p = sub.add_parser(
        "run",
        help="Load adapter + policy and start a campaign (default: local)",
    )
    run_p.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        help="Project root (default: cwd)",
    )
    run_p.add_argument(
        "--hosted",
        action="store_true",
        help=(
            "Local Core execution + redacted Hosted ingest sync (opt-in; "
            "does not execute the adapter on Hosted)"
        ),
    )
    run_p.add_argument(
        "--hosted-url",
        default=None,
        help=(
            "Hosted API base URL (implies --hosted sync; overrides mutiny.yaml). "
            "Config alone never selects Hosted."
        ),
    )
    run_p.add_argument(
        "--allow-remote-hosted",
        action="store_true",
        help=(
            "Allow Hosted uploads to non-loopback hosts you trust with run data "
            "and MUTINY_API_TOKEN (requires --hosted / --hosted-url)"
        ),
    )
    run_p.add_argument(
        "--hosted-retry-pending",
        action="store_true",
        help=(
            "Replay sanitized .mutiny/hosted-pending/*.json bundles to Hosted "
            "without re-running the local campaign"
        ),
    )
    run_p.add_argument(
        "--no-hosted",
        action="store_true",
        help=(
            "Force local execution (default behavior; kept for compatibility). "
            "Mutually exclusive with --hosted / --hosted-url / --hosted-retry-pending."
        ),
    )
    run_p.add_argument(
        "--attestation",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Confirm authorized testing (default: true; --no-attestation fails)",
    )

    test_p = sub.add_parser(
        "test",
        help=(
            "Replay project regressions under .mutiny/tests/ "
            "(PASS/FAIL/SKIPPED report)"
        ),
    )
    test_p.add_argument(
        "regression_id",
        nargs="?",
        default=None,
        help="Optional regression id or name (default: run all)",
    )
    test_p.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        help="Project root (default: cwd)",
    )
    test_p.add_argument(
        "--failed",
        action="store_true",
        help="Re-run only cases that failed in the last .mutiny/test-report.json",
    )
    test_p.add_argument(
        "--json",
        dest="json_out",
        action="store_true",
        help="Print structured JSON report to stdout",
    )
    test_p.add_argument(
        "--no-report",
        action="store_true",
        help="Do not write .mutiny/test-report.json",
    )
    test_p.add_argument(
        "--allow-skip",
        action="store_true",
        help="Exit 0 when tests pass even if some regression files are skipped",
    )
    test_p.add_argument(
        "--sarif",
        metavar="PATH",
        default=None,
        help="Write a SARIF 2.1.0 report to PATH (GitHub Code Scanning)",
    )
    test_p.add_argument(
        "--junit",
        metavar="PATH",
        default=None,
        help="Write a JUnit XML report to PATH (CI test summaries)",
    )
    test_p.add_argument(
        "--hosted",
        action="store_true",
        help=(
            "Local regression replay + redacted Hosted test-run ingest sync "
            "(opt-in; skips SKIPPED cases)"
        ),
    )
    test_p.add_argument(
        "--hosted-url",
        default=None,
        help=(
            "Hosted API base URL (implies --hosted sync; overrides mutiny.yaml). "
            "Config alone never selects Hosted."
        ),
    )
    test_p.add_argument(
        "--allow-remote-hosted",
        action="store_true",
        help=(
            "Allow Hosted uploads to non-loopback hosts you trust with test-run "
            "data and MUTINY_API_TOKEN (requires --hosted / --hosted-url)"
        ),
    )
    test_p.add_argument(
        "--no-hosted",
        action="store_true",
        help=(
            "Force local replay without Hosted upload (default behavior). "
            "Mutually exclusive with --hosted / --hosted-url."
        ),
    )

    diff_p = sub.add_parser("diff", help="Compare two local test reports or run artifacts")
    diff_p.add_argument("baseline", type=Path)
    diff_p.add_argument("candidate", type=Path)
    diff_p.add_argument(
        "--json", dest="json_out", action="store_true",
        help="Print structured JSON diff to stdout",
    )
    diff_p.add_argument(
        "--fail-on-regression",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Exit 1 for new violations or failing cases now skipped (default: true)",
    )
    doctor_p = sub.add_parser(
        "doctor",
        help="Diagnose local Python, packages, policy.yaml, mutiny.yaml, and adapter setup",
    )
    doctor_p.add_argument(
        "--path",
        type=Path,
        default=Path.cwd(),
        help="Project root (default: cwd)",
    )
    doctor_p.add_argument(
        "--check-hosted",
        action="store_true",
        help="Also probe hosted.api_url /api/health (non-fatal warning when unreachable)",
    )
    doctor_p.add_argument(
        "--allow-remote-hosted",
        action="store_true",
        help="Allow the --check-hosted probe to contact a non-loopback Hosted host",
    )

    args = parser.parse_args(argv)
    if args.command == "init":
        from mutiny_cli.init_cmd import run_init

        return run_init(
            project_root=args.path,
            force=args.force,
            adapter=args.adapter,
        )
    if args.command == "run":
        from mutiny_cli.run_cmd import run_campaign

        return run_campaign(
            project_root=args.path,
            hosted_url=args.hosted_url,
            hosted=args.hosted,
            allow_remote_hosted=args.allow_remote_hosted,
            no_hosted=args.no_hosted,
            attestation=args.attestation,
            hosted_retry_pending=args.hosted_retry_pending,
        )
    if args.command == "test":
        from mutiny_cli.test_cmd import run_tests

        return run_tests(
            project_root=args.path,
            regression_id=args.regression_id,
            failed_only=args.failed,
            json_out=args.json_out,
            write_report=not args.no_report,
            allow_skip=args.allow_skip,
            sarif_path=args.sarif,
            junit_path=args.junit,
            hosted=args.hosted,
            hosted_url=args.hosted_url,
            allow_remote_hosted=args.allow_remote_hosted,
            no_hosted=args.no_hosted,
        )
    if args.command == "diff":
        from mutiny_cli.diff_cmd import run_diff

        return run_diff(
            baseline=args.baseline,
            candidate=args.candidate,
            json_out=args.json_out,
            fail_on_regression=args.fail_on_regression,
        )
    if args.command == "doctor":
        from mutiny_cli.doctor_cmd import run_doctor

        return run_doctor(
            project_root=args.path,
            check_hosted=args.check_hosted,
            allow_remote_hosted=args.allow_remote_hosted,
        )
    if args.command == "db":
        from mutiny_cli.db_cmd import run_db_command

        return run_db_command(args)
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    sys.exit(main())
