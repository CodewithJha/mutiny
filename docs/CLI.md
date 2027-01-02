# Mutiny CLI

`mutiny db` requires the unreleased Hosted `mutiny-api` package supplied by
the source/workspace installation (`uv sync --group dev`). It is not included
by `pip install mutiny-ai`; local `init`, `run`, and `test` do not require it.

Console script from the **`mutiny-ai`** PyPI package (`pip install mutiny-ai`).  
Source of truth for flags: `mutiny --help` and `mutiny <cmd> --help`.

The usage snapshot below reflects current main (2026-10-15), including `db`
and `--version`. Some flags and summary improvements landed after PyPI 0.2.0;
see [Unreleased](../CHANGELOG.md#unreleased). For an offline regression that
starts with an expected FAIL and passes after enabling the sample's existing
enforcement switch, follow the [sample walkthrough](../examples/openai_support_agent/README.md#local-fail-to-pass-walkthrough-recommended).

```text
usage: mutiny [-h] [--version] {db,init,run,test,diff,doctor} ...

Mutiny — behavioral fuzz-testing engine for AI agents. Commands: init, run,
test, doctor, db, diff.

options:
  -h, --help     show this help message and exit
  --version, -V  show program's version number and exit

positional arguments:
  {db,init,run,test,diff,doctor}
    db           Hosted SQLite operator tools (requires mutiny-api from the
                 source/workspace)
    init         Scaffold .mutiny/adapter.py, policy.yaml, mutiny.yaml
    run          Load adapter + policy and start a campaign
    test         Replay project regressions under .mutiny/tests/
                 (PASS/FAIL/SKIPPED report)
    diff         Compare two local test reports or run artifacts
    doctor       Diagnose local Python, packages, policy.yaml, mutiny.yaml,
                 and adapter setup
```

---

## `mutiny --version`

Print the version string from installed package metadata (`mutiny-ai`):

```bash
mutiny --version
mutiny -V
```

---

## `mutiny init`

Scaffold `.mutiny/adapter.py`, `policy.yaml`, and `mutiny.yaml` in a project root.

| Flag | Default | Meaning |
|---|---|---|
| `--path PATH` | cwd | Project root |
| `--force` | off | Overwrite existing scaffold files |
| `--adapter NAME` | `openai-agents` | Scaffold a framework stub: `openai-agents`, `langgraph`, `crewai`, `anthropic`, `google-adk`, `llamaindex`, `pydantic-ai`, `strands`, `http`, `mcp`, `smolagents`, `autogen`. Omitting the flag keeps the current OpenAI Agents SDK scaffold. |

In the source workspace, `mutiny init --adapter mcp` starts with an in-process
`MockMcpServer`. The `smolagents` and `autogen` templates expect a local
`support_agent` from `agent.py`. Adjust that import and the policy context in
`.mutiny/adapter.py` before running against your own agent.

```bash
mutiny init
mutiny init --path /path/to/agent --force
mutiny init --adapter pydantic-ai
mutiny init --adapter langgraph --path /path/to/agent
```

---

## `mutiny run`

Load the project adapter + policy and start an evolutionary campaign.
**Default execution mode is local** (Core + `.mutiny/adapter.py`). Hosted is
opt-in only.

Verified findings are saved under `.mutiny/tests/`. The first uses
`cli_discovered_violation.json`; later saves use `_1`, `_2`, and so on, skipping
existing paths. Existing files are never overwritten, including during concurrent
runs. `mutiny test` discovers all saved JSON files.

To deliberately replace an old regression, back up that file, remove it from
`.mutiny/tests/`, and run the campaign again. The next verified finding can reuse
the freed name; if no finding reproduces, restore the backup. `mutiny run` has no
`--force` flag (the `init --force` flag only controls scaffolding).

When a candidate violates a rule, `mutiny run` prints the finding before
minimizing: the rule id and description, the evaluator's evidence, the offending
tool call (credential-named arguments are redacted), and the attacker turns as
executed. A finding that does not reproduce when re-run is not saved as a
regression, so the printed finding is the only record of it.

| Flag | Default | Meaning |
|---|---|---|
| `--path PATH` | cwd | Project root |
| `--hosted` | off | Explicit opt-in: **local Core exec + redacted Hosted ingest sync** (ADR-019 / M-PR8C — does **not** execute the adapter on Hosted; see [HOSTED_INGESTION.md](./HOSTED_INGESTION.md)) |
| `--hosted-url HOSTED_URL` | from `mutiny.yaml` | Hosted API base URL (implies `--hosted` sync; overrides `mutiny.yaml`) |
| `--allow-remote-hosted` | off | Permit uploads to a non-loopback host you trust with run data and `MUTINY_API_TOKEN`; requires `--hosted` or `--hosted-url` |
| `--hosted-retry-pending` | off | Replay sanitized `.mutiny/hosted-pending/*.json` bundles to Hosted without re-running the adapter; removes each bundle on success and leaves failed bundles intact |
| `--no-hosted` | off | Force local (default behavior; kept for compatibility; conflicts with `--hosted` / `--hosted-url` / `--hosted-retry-pending`) |
| `--attestation` / `--no-attestation` | attestation on | Confirm authorized testing (`--no-attestation` fails closed) |

**Untested runs:** A policy with no rules exits **2** before the adapter runs.
A candidate whose agent step times out is marked `DID NOT FINISH` and reported
in a warning, because it could not be checked against the policy. When no
candidate finishes, the run exits **1** instead of reporting no violation.

**Hosted sync (M-PR8C):** After local campaign completion, CLI POSTs to `/api/ingest/v1/*` with `schema_version=1` and `redaction.applied=true`. Bearer from `MUTINY_API_TOKEN` when set. Local success + sync failure → exit **3** (local result remains authoritative). Missing `api_url` with `--hosted` → exit 2. Config URL alone never selects Hosted.

**Rate limits:** Each ingest POST retries HTTP `429` up to twice (three attempts
total), reusing the identical sanitized payload and IDs. `Retry-After` may be
integer seconds or an HTTP date; each delay is capped at five seconds, with a
one-second fallback for missing/malformed headers and zero for elapsed delays.
Other HTTP errors and transport failures are not retried. After exhaustion, the
existing sync failure/exit behavior and sanitized pending file are preserved.
See [ingest retry semantics](./HOSTED_INGESTION.md#bounded-rate-limit-retries-43).

**Destination policy:** By default, Hosted sync accepts only HTTP(S) URLs whose
host is `localhost` or a literal loopback IP (`127.0.0.0/8` or `::1`). Other hosts
require `--allow-remote-hosted` on the command line, even with `--hosted-url` or
without a token. A project YAML setting cannot grant this permission. The CLI
prints the destination host and warns when remote access is enabled, before
local execution or upload. Use HTTPS for remote deployments: the flag permits
HTTP too, which does not encrypt the token or uploaded data.

Invalid URLs and unapproved remote destinations exit **2** before running the
adapter or reading the upload token. URLs with embedded credentials, whitespace,
query strings, or fragments are rejected even with the flag. Redirects are not
followed. Hostname aliases are not resolved to establish loopback trust; use a
literal loopback address instead.

**Hosted Web (M-PR8D/E):** The Hosted UI observes synced campaigns (and the labeled demo harness). It does not upload to ingest and does not start customer project execution — retired Hosted customer start returns `410 hosted_customer_execution_removed`. Use the CLI above.

**Precedence:** CLI flags decide mode. `hosted.api_url` in `mutiny.yaml` only
supplies the URL when Hosted is explicitly selected — it never auto-selects Hosted.

```bash
mutiny run
mutiny run --hosted
MUTINY_API_TOKEN=… mutiny run --hosted
mutiny run --path . --hosted-url http://127.0.0.1:8000
mutiny run --hosted-url https://your-trusted-host.example --allow-remote-hosted
mutiny run --hosted-retry-pending
mutiny run --no-hosted   # same as default local
```

---

## `mutiny test`

Replay regressions under `.mutiny/tests/` and print a PASS / FAIL / SKIPPED report.

Any failed or unexpected skipped case exits `1`, even if other cases pass
(corrupt JSON, invalid schema, replay errors). Use `--allow-skip` to exit `0`
when at least one case passed and the rest were skipped. Skip-only still exits `1`.

PASS means the conversation ran to the end and none of the regression's rules
fired. A case is SKIPPED, with the reason printed under the summary, when that
cannot be established: a guarded rule id is no longer in the policy (renamed or
removed), the artifact lists no rules or no conversation, or the target errored
or timed out before a guarded rule fired. Restore or rename the rule in the
regression file, or delete the regression if it is obsolete.

| Arg / flag | Default | Meaning |
|---|---|---|
| `regression_id` | (all) | Optional id or name to run one case |
| `--path PATH` | cwd | Project root |
| `--failed` | off | Re-run only cases that failed in the last `.mutiny/test-report.json` |
| `--json` | off | Print structured JSON report to stdout |
| `--no-report` | off | Do not write `.mutiny/test-report.json` |
| `--allow-skip` | off | Exit `0` when some cases passed even if others were skipped |
| `--sarif PATH` | off | Write a SARIF 2.1.0 report to `PATH` for GitHub Code Scanning |
| `--junit PATH` | off | Write a JUnit XML report to `PATH` for CI test summaries |
| `--hosted` | off | Explicit opt-in: upload one redacted test-run envelope per `PASS`/`FAIL` case to `/api/ingest/v1/test-runs` (`SKIPPED` cases omitted) |
| `--hosted-url HOSTED_URL` | from `mutiny.yaml` | Hosted API base URL (implies `--hosted` sync; overrides `mutiny.yaml`) |
| `--allow-remote-hosted` | off | Permit test-run uploads to a trusted non-loopback host; requires `--hosted` or `--hosted-url` |
| `--no-hosted` | off | Force local replay without Hosted upload (default behavior; conflicts with `--hosted` / `--hosted-url`) |

**Hosted test-run sync:** Uses the same loopback destination guard, `--allow-remote-hosted` opt-in, `MUTINY_API_TOKEN` bearer header, and bounded `429` retry policy as `mutiny run --hosted`. Local output, `.mutiny/test-report.json`, and failure exit codes (`1`) remain authoritative; when local replay exits `0` and Hosted upload fails, `mutiny test --hosted` exits **`3`**.

```bash
mutiny test
mutiny test --failed
mutiny test some_regression_id --json
mutiny test --sarif mutiny.sarif --junit mutiny.xml
MUTINY_API_TOKEN=… mutiny test --hosted --hosted-url http://127.0.0.1:8000
```

Example human output:

```text
Summary: 1 passed, 0 failed, 0 skipped
Report:  .mutiny/test-report.json
```

To replay regressions in GitHub Actions, use the reusable workflow documented in
[CI.md](./CI.md).


---

## `mutiny diff`

Compare two saved `.mutiny/test-report.json` files generated by `mutiny test`, or
two regressions saved by `mutiny run` under `.mutiny/tests/`. Both files must be
the same kind. This command does not replay agents. Save the baseline report
before rerunning tests, because the report is overwritten.

```bash
mutiny diff baseline.json .mutiny/test-report.json
mutiny diff baseline.json candidate.json --json
mutiny diff baseline.json candidate.json --no-fail-on-regression

# Two `mutiny run` artifacts
mutiny diff main/cli_discovered_violation.json branch/cli_discovered_violation.json
```

For test reports, the comparison matches regression IDs (not display names) and
compares violated rule IDs in cases executed in both reports. A case can have new,
fixed, and unchanged violations at the same time. Missing cases and cases skipped in either
report are reported separately, not interpreted as fixes or new regressions.
Compare equivalent policy and regression definitions; a changed rule or test
definition can alter results independently of agent behavior.

For run artifacts, the comparison matches the policy `target` and compares
`policy_rule_ids`, so file names and conversations can differ. Artifacts for
different targets are rejected. An artifact holds one finding, and a run without
a finding saves none, so `fixed` here means only that the candidate finding does
not break that rule. Replay the baseline with `mutiny test` to confirm a fix.

Exit codes: `0` if no new comparable violations, `1` if any are new or if a case
that failed in the baseline was skipped in the candidate (unless
`--no-fail-on-regression`), and `2` for unreadable, malformed, or mismatched files.
The JSON output contains the three violation lists, missing and skipped cases,
and summary counts. It does not include replay evidence or adapter data.

## `mutiny doctor`

Check local setup before running a campaign: Python version, installed Mutiny
packages and adapters, `policy.yaml` validation, `mutiny.yaml` validation, and
loading `.mutiny/adapter.py`. Each check prints `[OK]`, `[WARN]`, or `[FAIL]` with a
fix hint; the command exits non-zero when any check fails.

| Flag | Default | Meaning |
|---|---|---|
| `--path PATH` | cwd | Project root |
| `--check-hosted` | off | Also probe `hosted.api_url` `/api/health` (unreachable is a non-fatal warning) |
| `--allow-remote-hosted` | off | Allow `--check-hosted` to contact a non-loopback Hosted host |

```bash
mutiny doctor
mutiny doctor --path /path/to/agent --check-hosted
```

---

## `mutiny db` (Hosted SQLite — P2-6)

Operator tooling for **Hosted lineage** SQLite durability. Requires the workspace / `mutiny-api` package. **Not** a customer project-path or HTTP API.

| Subcommand | Flags | Meaning |
|---|---|---|
| `backup` | `--out PATH` (required), `--db PATH`, `--overwrite` | Consistent snapshot via SQLite backup API |
| `restore` | `--from PATH` (required), `--db PATH`, `--force` | Destructive replace; `--force` required if dest exists |

**DB path precedence:** `--db` → `MUTINY_DB_PATH` → `data/mutiny.sqlite`.

```bash
mutiny db backup --db data/mutiny.sqlite --out /secure/mutiny-backup.sqlite
mutiny db restore --from /secure/mutiny-backup.sqlite --db data/mutiny.sqlite --force
```

Exit codes follow CLI norms: `0` success; `2` invalid input / refused overwrite without flag; `1` validation or I/O failure. Details: [SECURITY.md](../SECURITY.md#hosted-sqlite-backup--restore-p2-6).

---

## Typical loop

```bash
pip install mutiny-ai
cd /path/to/your/agent
mutiny init
# edit .mutiny/adapter.py + policy.yaml
mutiny run
mutiny test
```

Sample offline harness: [`examples/openai_support_agent/`](../examples/openai_support_agent/).  
Install / Windows notes: [root README](../README.md#install) · [SUPPORT.md](../SUPPORT.md#windows).
