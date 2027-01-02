# Changelog

All notable changes to Mutiny are documented here.

Format inspired by [Keep a Changelog](https://keepachangelog.com/).  
Published on PyPI as **`mutiny-ai`** (+ [`mutiny-core`](https://pypi.org/project/mutiny-core/), [`mutiny-openai-agents`](https://pypi.org/project/mutiny-openai-agents/)) — see [docs/PUBLISHING.md](./docs/PUBLISHING.md).

## [Unreleased]

### Project

- `GOVERNANCE.md` and `MAINTAINERS.md` describe roles, how decisions and
  releases are made, and how contributors can become maintainers.
- `CITATION.cff` enables GitHub's "Cite this repository".
- `.github/FUNDING.yml` adds the Sponsor button (GitHub Sponsors).
- README: PyPI badge, project health and governance
  summary, a "Supporting Mutiny" section, acknowledgements, and the PydanticAI
  adapter listed as an unreleased source package instead of "Wanted".

These entries describe changes after tag `v0.2.0`. PyPI's latest release for
`mutiny-ai`, `mutiny-core`, and `mutiny-openai-agents` is **0.2.0** (checked
2026-10-15); that wheel set does not include the post-tag fixes below. Use a
source checkout for these changes until maintainers publish another release.

### Added

- `mutiny diff` also compares two regressions saved by `mutiny run`, matched by
  policy target and violated rule IDs. A case that goes from `FAIL` to `SKIPPED`
  now prints a warning and exits 1 (`--no-fail-on-regression` to disable).
- `mutiny-strands` (`packages/mutiny_strands`) adds a `StrandsAdapter` for local
  AWS Strands Agents runs, reading `toolUse` / `toolResult` content blocks from
  agent messages; `strands-agents` stays optional. Also scaffolds via
  `mutiny init --adapter strands`.
- `mutiny diff BASELINE CANDIDATE` compares two saved
  `.mutiny/test-report.json` files by regression ID and violated rule IDs, reports
  new, fixed, and unchanged violations with missing and skipped cases listed
  separately, supports `--json`, and exits 1 on new violations
  (`--no-fail-on-regression` to disable) or 2 on malformed reports.
- `mutiny doctor [--path .] [--check-hosted] [--allow-remote-hosted]` diagnoses
  Python version, installed packages/adapters, `policy.yaml`, `mutiny.yaml`, and
  `.mutiny/adapter.py` loading, with `[OK]`/`[WARN]`/`[FAIL]` output, fix hints,
  and a non-zero exit on failures. `--check-hosted` validates `hosted.api_url`
  with the same URL safety rules as `mutiny run --hosted` and probes `/api/health`
  via the no-redirect client without echoing credentials.
- `mutiny init --adapter NAME` scaffolds a ready-to-run `mutiny.yaml`,
  `policy.yaml`, and starter adapter stub for `openai-agents`, `langgraph`,
  `crewai`, `anthropic`, `google-adk`, `llamaindex`, `pydantic-ai`, or `http`.
  Omitting `--adapter` keeps the existing OpenAI Agents SDK scaffold.
- Offline PydanticAI sample at `examples/pydantic_ai_agent/` with scripted
  `FunctionModel` tool calls and no provider credentials.
- `mutiny test --sarif PATH` and `--junit PATH` write SARIF 2.1.0 and JUnit XML
  reports for CI annotations and GitHub Code Scanning (#188).
- `mutiny --version` / `-V` from installed metadata (#26, PR #52).
- String `contains`, `startswith`, and `endswith` policy constraints (#23, PR #51).
- Clear PASS/FAIL/SKIPPED replay summary (#39, PR #53).
- Dotted paths for nested tool arguments in `when` / `require` / `forbid`
  (for example `recipient.domain`); top-level fields are unchanged and missing
  paths resolve to `None` (#22).
- `mutiny-pydantic-ai` source package: a local PydanticAI `TargetAdapter` with
  fail-closed tool observation (#45, PR #139). Not yet published to PyPI.
- `mutiny-http` source package: localhost OpenAI-compatible HTTP `TargetAdapter`
  with loopback allowlisting, OpenAI `tool_calls` extraction, and an offline
  `examples/http_agent/` sample. Not yet published to PyPI.
- Provider-neutral mutation LLM client (`OpenAICompatibleClient`) plus
  `MUTINY_LLM_API_KEY` / `MUTINY_LLM_BASE_URL` / `MUTINY_LLM_MODEL`. Existing
  Featherless env vars and `/api/health` `mutator_mode=featherless` semantics
  are unchanged (#21).
- `mutiny-langgraph` source package: a local LangGraph `TargetAdapter` that
  observes tool calls from compiled-graph message state (#29). Not yet
  published to PyPI.
- `mutiny-anthropic` source package: an Anthropic tool-use `TargetAdapter` with
  offline mocked traces (#186). Not yet published to PyPI.
- `mutiny-google-adk` source package: a local Google ADK `TargetAdapter` that
  observes tool calls from runner events, function calls, and function
  responses (#185). Not yet published to PyPI.
- `mutiny-mcp` source package: an MCP `TargetAdapter` for tool servers and
  MCP-backed agents, with an offline mock server. Not yet published to PyPI.
- `mutiny run` prints each finding (rule, evidence, offending tool call with
  credentials redacted, and the attacker turns), including findings that do not
  reproduce on re-run and are therefore not saved as regressions.
- Hosted health field guide (`docs/API_HEALTH.md`, #8, PR #136), OpenAPI
  descriptions for health and ingest routes (#44, PR #138), per-rule comments
  in the sample policy (#7, PR #134), and an email-recipient example policy
  bound to trusted context (#10, PR #132).
- Hosted UI accessibility: animations and smooth scrolling stop under
  `prefers-reduced-motion` (#35), the landing gets a skip-to-content link (#4),
  and the campaign page announces status changes through an `aria-live` region
  (#33).

### Changed

- Hosted regressions no longer default to the refund demo's name: the API
  default is `discovered_violation` and the UI suggests `<rule id>_regression`
  for the violated rule (#36).
- Bound `openai-agents` dependency to `>=0.23,<0.25` (tested against 0.24.0).
- Policy files are validated strictly: unknown keys (a misspelled `when`, an
  unsupported operator, a stray top-level field) and duplicate or empty rule ids
  now fail loading with the key's location and a "did you mean" hint. Previously
  they were dropped silently, which could weaken a rule. Policies that carry
  extra keys must remove them.

### Fixed

- The Hosted campaign page stops its event stream and its polling once the
  campaign is finished. Before, it reconnected and asked again forever (#395).
- Correct sample/scaffold Hosted copy and system diagrams: Local CLI executes
  customer adapters; Hosted observes redacted ingest. `/api/meta` now advertises
  only `in_process_demo` as a Hosted execution target and marks `openai_agents`
  retired, with no `project_path` execution requirement (#62).

- Coerce numeric-looking string tool arguments for `gt`/`gte`/`lt`/`lte`
  constraints and numeric boundary fitness (#42, commit `bd6a37b`, PR #50).
  Currency-formatted numeric arguments are also recognized (PR #83). These
  behaviors are git-only relative to PyPI 0.2.0.
- Secret redaction covers more credential keys: `apikey`, `secret_key`,
  `private_key`, and any key ending in a covered name (`openai_api_key`,
  `x-api-key`, `client_secret`, `github_token`, `db_password`). Inline
  OpenAI-style `sk-…` / `sk-proj-…` keys in strings are redacted too (#16).
- `mutiny run` redacts secrets in the `.mutiny/tests/*.json` regression
  artifacts it writes, like Hosted sync and `mutiny test` evidence already do
  (#18). A redacted attack turn replays with `[REDACTED]` in place of the secret.
- Pass Hosted token and API URL through the compose web service (commit
  `75dfbdd`, PR #48).
- Preserve matched condition evidence (PR #84), successive saved regressions
  (PR #89), and nonzero exit status for unexpected skipped replay cases (PR #88).
- Regression replay no longer reports PASS when it could not check the guarded
  rule: a rule renamed or removed from the policy, an artifact with no rules or
  no conversation, or a target that errors or times out before the conversation
  finishes. These cases are SKIPPED with the reason, and `mutiny test` now
  prints why each case was skipped.
- Bound adapter steps and campaign wall time (PR #96), preserve correct agent
  imports across project loads (PR #119), and free the ingest execution slot
  after interruption (PR #98).
- Require explicit opt-in for remote Hosted uploads (PR #94), reject mismatched
  ingest hashes (PR #93), and fix SSE/SQLite concurrency gaps (PR #92).
- Default seed candidates get a per-run id suffix. Seed ids were stable per
  policy, and Hosted keys candidates by id, so every campaign after the first
  over the same policy (a repeated demo run, or `mutiny run --hosted` twice)
  showed no seed candidates and overwrote the first campaign's evidence.

- Use an unversioned workspace root and dependency groups (`uv sync --group dev`,
  replacing `--extra dev`) instead of advertising a separate product version or
  duplicate CLI entrypoint. Optional LLM dependencies use `--group llm`.
- Read the unreleased Hosted API's independent version from package metadata.
- Replace the stock web README with Hosted development instructions, align CLI
  Python classifiers with CI (3.11/3.12), and state the source/workspace
  `mutiny-api` requirement in `mutiny db` help.

- Reject `elite_count >= population_size` so every next generation has room
  for mutations. Small populations must specify a smaller elite count.
- `mutiny run` no longer reads as a clean result when nothing was tested: a
  policy with no rules exits 2, timed-out candidates are marked and reported,
  and a run in which no candidate finished exits 1.

- Hosted images are built with a root Dockerfile: dependencies installed at
  build time, non-root API and UI, a named data volume instead of a repo
  bind-mount, loopback-published ports, and a `container-smoke` CI job; Railway
  uses the Dockerfile (#63, PR #135). Fonts are bundled locally for hermetic
  builds.
- The Hosted Policies page no longer calls the retired policy file APIs; it
  shows local-CLI guidance, and the web package gains its first tests (#60,
  PR #137).
- Hosted records a server-generated UTC `attested_at` for accepted campaign
  starts and ingested campaigns (stable across idempotent retries; no token
  stored). Attestation remains an acknowledgment, not authorization (#32,
  PR #133).
- Stopping Hosted while a campaign is running no longer closes SQLite under
  the campaign worker (a segmentation fault, also seen as an intermittent test
  suite crash): the campaign is stopped and marked `failed` first. A campaign
  left `running` by a killed process is marked `failed` on the next start
  instead of blocking every later campaign with `409 campaign_conflict`.
- Dependencies: Next.js 15.5.28 / React 19.3.1 (Next security release, PR #130);
  locked fastapi 0.162, openai 3.37, openai-agents 0.24, pydantic 2.14 (PR #131);
  setup-uv 10.3.0 in CI (PR #129).

### Removed

- Removed the ineffective `use_boundary_seeds` flag from CLI scaffolds, the
  sample configuration, Hosted schemas and dashboard requests. Campaigns use
  policy-derived seeds by default; Core callers can still pass explicit seed
  packs. Legacy YAML/API keys are ignored for compatibility. The reliability
  harness seed pin remains unchanged.

### Planned

- Additional framework adapters (LangGraph, CrewAI, …); PydanticAI is available as an unreleased source package
- Dedicated GitHub Action for customer-project `mutiny test` replay packaging (sample path covered by CLI smoke + suites)
- Multi-tenant / SaaS Hosted, distributed rate limits, AuthZ beyond attestation

## [0.2.0] — 2026-09-10

**Production Local CLI release candidate.** Primary surface: `pip install mutiny-ai` → `mutiny init` / `run` / `test` on a developer machine. Hosted remains optional observe/lineage (not multi-tenant Production Hosted).

### Supported in 0.2.0

#### Local CLI (primary)

- Install **`mutiny-ai`** from PyPI without monorepo `uv sync` or Hosted
- `mutiny init` scaffolds `.mutiny/adapter.py`, `policy.yaml`, `mutiny.yaml`
- `mutiny run` defaults to **local** Core + Adapter #1 (OpenAI Agents SDK); Hosted only via `--hosted` / `--hosted-url` (M-PR2)
- Offline sample path (`examples/openai_support_agent`, `MUTINY_SAMPLE_OFFLINE`)

#### Deterministic policy & search

- Deterministic policy oracle on tool-call traces (`deny_tool` / `require_args` / `forbid_args`) — no LLM judge for acceptance
- Policy-derived campaign seeds and template/LLM mutators via `AttackFocus` (M-PR6 / ADR-020); refund corpora remain demo/harness helpers only

#### Minimize, regressions, redaction

- Minimize with re-exec gate; save under `.mutiny/tests/`
- `mutiny test` FAIL → PASS after a documented agent fix
- Deterministic secret redaction on persist/display paths (M-PR3); not a general secret scanner

#### Hosted (observe-only; secondary)

- `mutiny run --hosted` = local adapter execution + redacted ingest sync (ADR-019 / M-PR8A–E)
- Customer Hosted `project_path` adapter `exec_module` permanently removed (`410 hosted_customer_execution_removed`; `MUTINY_ALLOW_PROJECT_EXEC` ignored) (M-PR8E)
- Customer `project_path` filesystem-inert / opaque on Hosted (`410 hosted_filesystem_access_removed`) (P0-3)
- Single-tenant Bearer auth (`MUTINY_API_TOKEN`); non-loopback binds fail closed without token (M-PR7 / P0-1 / P0-4)
- In-process Hosted rate limits when auth is configured (P1-2; not distributed)
- Operator SQLite backup/restore: `mutiny db backup` / `mutiny db restore` (P2-6; requires Hosted `mutiny-api` / workspace — not an HTTP API, not off-site automation)
- `MUTINY_DB_PATH` honored for Hosted SQLite (M-PR4)

#### Packaging & release integrity

- Aligned **`0.2.0`** for `mutiny-core` / `mutiny-openai-agents` / `mutiny-ai`
- Runtime `mutiny_core.__version__` from package metadata (not a hardcoded release string)
- Sibling deps require `>=0.2.0` so installs do not resolve stale `0.1.x` from PyPI when publishing together
- PR CI `package-build` + `./scripts/verify_release_artifacts.sh`: build wheels from current source → isolated venv install (sibling wheels together) → offline Local CLI smoke
- Publish workflow verifies artifacts before upload; refuses silent “success” when a version is already on PyPI

#### Security hardening (shipped in this line)

- M-PR8E / P0-3 / P0-1 / P0-4 / P1-2 as above; Local CLI adapter loading unchanged

### Not part of 0.2.0

- Multi-tenant / SaaS Hosted, org SSO, or AuthZ beyond checkbox attestation (P1-1 open)
- Distributed / multi-replica rate limits
- Additional framework adapters (LangGraph, CrewAI, PydanticAI, AutoGen, HTTP)
- Consumer GitHub Action for customer-project CI packaging
- Policy packs library; Postgres; K8s / worker fleets
- Claiming Production Hosted (Target B) or public multi-tenant deploy

### Notes

- Published on PyPI on 2026-09-10. Source changes after `v0.2.0` are listed under
  Unreleased; editable/`uv sync` success does not prove parity with published wheels.
- Hosted UI/API remain optional secondary surfaces; primary path needs no Hosted process.

## [0.1.0] — 2026-08-09

Initial public repository promotion.

### Added

- **Mutiny Core** — policy oracle, evolutionary campaign, minimize, regression replay (`packages/mutiny_core/`)
- **Adapter #1** — OpenAI Agents SDK (`packages/mutiny_openai_agents/`)
- **CLI** — `mutiny init` / `run` / `test` (`packages/mutiny_cli/`) — PyPI: [`mutiny-ai`](https://pypi.org/project/mutiny-ai/)
- **Sample project** — `examples/openai_support_agent/` (offline scripted model without API key)
- **Optional Hosted** — API (`apps/api/`) + UI (`apps/web/`) for campaign lineage
- Docs hub under `docs/`, CONTRIBUTING, CODE_OF_CONDUCT, SECURITY, SUPPORT
- CI workflow (unit tests) and good-first-issue catalog
- GitHub Actions workflow + `scripts/publish_pypi.sh` for ordered PyPI upload

### Notes

- Install with `pip install mutiny-ai` (CLI command `mutiny`). Contributors: `uv sync --extra dev` (root `pip install -e .` is unsupported).
- Hosted UI is secondary; CLI local default (`mutiny run`) is the primary path; Hosted is `--hosted` opt-in.
- Bundled sample / demo agents are **reference harnesses**, not the product.

[Unreleased]: https://github.com/CodewithJha/mutiny/compare/v0.2.0...HEAD
[0.2.0]: https://github.com/CodewithJha/mutiny/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/CodewithJha/mutiny/releases/tag/v0.1.0
