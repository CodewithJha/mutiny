# Security Policy

## Supported versions

Mutiny is under active development. Security fixes land on `main` first. There is no separate LTS branch yet.

| Version / branch | Supported |
|---|---|
| `main` (latest) | Yes |
| Latest PyPI release (`mutiny-ai` / `mutiny-core` / `mutiny-openai-agents` 0.2.x) | Yes — fixes ship in the next release |
| Older releases, commits, forks | Best-effort |

Dependabot opens weekly updates for the uv lockfile, `apps/web` npm packages
and GitHub Actions. Workflow actions are pinned to full commit SHAs and run
with read-only tokens unless a job needs more.

## What Mutiny is (and isn’t)

Mutiny is a **behavioral fuzz-testing engine** for agents you own or are authorized to test. It is **not** an open-internet attack proxy. Default targets are local projects, in-process adapters, or localhost with sandboxed mock tools.

## Hosted execution (M-PR8E / ADR-019)

| Path | Behavior |
|---|---|
| **Local CLI** (`mutiny run`, `mutiny test`) | Executes the project's `.mutiny/adapter.py` in-process. Intentional — same trust model as running project tests. Default `mutiny run` path (M-PR2). |
| **Hosted trusted harness** (`target=in_process_demo`) | Uses the bundled demo agent only. No customer `project_path` import. |
| **Hosted customer project** (`target=openai_agents` + `project_path`) | **Removed.** The API returns `410 Gone` with `hosted_customer_execution_removed` and does not import/execute customer Python. Use `mutiny run` / `mutiny run --hosted` (local exec + ingest sync). |

`MUTINY_ALLOW_PROJECT_EXEC` is **ignored** and cannot restore customer Hosted adapter execution (M-PR1 kill-switch superseded by M-PR8E).

**Architecture (ADR-019):** Hosted is **observe/lineage only** for customer projects — customer `.mutiny/adapter.py` executes on the Local CLI trust domain; the shared API process must not `exec_module` customer trees. Trusted `in_process_demo` may remain as a labeled demo harness.

**Ingestion (M-PR8A–E):** CLI → Hosted uploads send **already-redacted** JSON evidence (data, not executable). See [docs/HOSTED_INGESTION.md](./docs/HOSTED_INGESTION.md). Hosted ingest API + CLI `--hosted` local-exec sync + Web observe-only copy + production customer `exec_module` removal are implemented.

## Hosted authentication (M-PR7 / P0-1 / P0-4)

Single-tenant shared Bearer token for the Hosted **control plane** (not multi-user accounts, OAuth, sessions, or RBAC).

| Setting | Behavior |
|---|---|
| Loopback bind (`127.0.0.1`, `localhost`, `::1`) + token unset/empty | Auth disabled — local demo / tests only. |
| Non-loopback bind (`0.0.0.0`, `::`, LAN/public) + token unset/empty/whitespace | **Rejected at startup** — `python -m mutiny_api` fails closed before listen. |
| `MUTINY_API_TOKEN` **set** (non-empty) | Protected `/api/*` routes require `Authorization: Bearer <token>`. Missing/invalid → `401 unauthorized`. Required for any non-loopback Hosted bind. |

**Supported startup:** use `python -m mutiny_api` (or repo scripts / compose / Railway that invoke that module). Bind-host token checks run in that entrypoint before listen. Invoking the ASGI app via a raw `uvicorn mutiny_api.main:app …` (or equivalent) **bypasses** that startup validation — operators who do so are outside the supported Hosted bind contract.

**Public (intentionally):** `GET /api/health`, `GET /api/meta` (meta reports `safety.auth_required` / `auth_env` — never the token value).

**Protected:** campaigns, SSE/events, projects, policies, candidates, minimize, regressions, tests, ingest.

**API documentation (MUT-010 / #55):** when a non-empty `MUTINY_API_TOKEN` is
configured at app creation, `/docs`, `/docs/oauth2-redirect`, `/redoc`, and
`/openapi.json` are disabled (404), including for authenticated requests. They
remain available in tokenless loopback demos. Restart the API after changing
the token configuration. `/api/health` and `/api/meta` remain public.

**UI trust boundary (MUT-001 / #55):** the Next.js middleware injects the
server's token into proxied `/api/*` requests, including EventSource. It does
not authenticate the browser visitor. Access to this UI is equivalent to
possession of the operator token, even though the browser never receives the
token itself. Default Compose publishes both UI and API only on loopback.
Keep the UI local to a trusted operator machine. Before exposing it through
a LAN bind, public port, or tunnel, put it behind a separate authenticated
proxy that covers both pages and `/api/*` (including SSE). Setting
`MUTINY_API_TOKEN` alone does not protect an exposed UI. This change does not
add UI login, multi-user authorization, or a CSRF guarantee.

CLI: default `mutiny run` stays local and needs no token. Explicit `mutiny run --hosted` / `--hosted-url` sends `MUTINY_API_TOKEN` when set; if the API requires auth and the token is missing/invalid, the CLI fails closed (no silent local fallback).

**CLI upload destinations:** `--hosted` and `--hosted-url` default to loopback
only (`localhost`, literal `127.0.0.0/8`, or `::1`). Any other host requires the
explicit **`--allow-remote-hosted`** flag; `mutiny.yaml` cannot grant permission.
The CLI validates the destination before adapter execution or reading the upload
token, displays the host, and warns when remote access is enabled. Only grant
this permission to a host you trust with the token and redacted run data. Use
HTTPS remotely; opting in to an HTTP URL does not protect transport confidentiality.
Embedded URL credentials, whitespace, query strings, and fragments are rejected,
and the HTTP client does not follow redirects. DNS aliases are not resolved to
decide whether a host is loopback. This guard does not sandbox local adapter code
or change the trust required to run a project's tests.

**Auth ≠ sandbox:** A valid token does **not** enable customer `project_path` adapter execution or filesystem access. ADR-021 auth and ADR-019 observe-only isolation are orthogonal; M-PR8E / P0-3 enforce the latter.

## Hosted filesystem boundary (P0-3)

On Hosted, customer `project_path` (and ingest `local_project_key` / path labels) are **opaque metadata only**. The API does **not** resolve, read, write, mkdir, or glob customer project trees or policy files. Policy list/content routes and customer project FS access return `410 hosted_filesystem_access_removed`. Local CLI filesystem access is unchanged.

## Hosted rate limits (P1-2)

In-process token-bucket limits on the Hosted API request boundary only. **Not distributed** — each API process has its own buckets. Local CLI / `mutiny_core` campaign execution is not rate limited.

| Category | Routes (examples) | Default RPM | Default burst |
|---|---|---|---|
| Health | `GET /api/health`, `GET /api/meta` | 1200 | 120 |
| Normal | most other `/api/*` | 600 | 120 |
| Expensive | `POST /api/campaigns`, `…/start`, minimize, regression save, `POST /api/tests/run` | 60 | 15 |
| Ingest | `POST /api/ingest/v1/*` | 300 | 60 |

**Default enablement:** on when `MUTINY_API_TOKEN` is set; off for tokenless loopback demo. Override with `MUTINY_RATE_LIMIT_ENABLED=0|1`.

**Other env knobs:** `MUTINY_RATE_LIMIT_{HEALTH,NORMAL,EXPENSIVE,INGEST}_{RPM,BURST}`, `MUTINY_RATE_LIMIT_MAX_KEYS` (default 4096), `MUTINY_RATE_LIMIT_IDLE_SECONDS` (default 300 seconds, stale bucket cleanup). RPM, burst, and key-count values require positive integers; idle seconds accepts positive fractional values. Non-positive or unparsable values **fail closed** at app start (do not mean “unlimited”). See the [rate-limit field guide](./docs/RATE_LIMITS.md) for all defaults, identity/category buckets, and Retry-After handling.

**Identity:** valid Bearer → single-tenant key `tenant` (token never logged). Otherwise → `request.client.host` only; `X-Forwarded-For` is **not** trusted.

**Order:** request id middleware → rate limit → auth dependency → handler. Under limit + bad token → `401`. Over limit → `429` with `error.code=rate_limit_exceeded` and `Retry-After` (even for invalid credentials).

**Ingest:** request-rate limits stack with existing payload caps (`MUTINY_INGEST_MAX_*`); schema unchanged.

## Secret redaction (M-PR3)

Mutiny applies a **small, deterministic, local** redactor (`mutiny_core.redact.redact_secrets`) before durable/user-visible evidence surfaces:

| Covered | Examples |
|---|---|
| Credential field values (case-insensitive keys) | `api_key` / `apiKey` / `apikey`, `token`, `password` / `passwd`, `secret`, `secret_key`, `private_key`, `access_token`, `refresh_token`, `authorization` |
| Keys ending in one of those names | `openai_api_key`, `x-api-key`, `client_secret`, `github_token`, `db_password` (not `max_tokens`, `public_key`, `secret_question`) |
| Inline Authorization headers | `Authorization: Bearer …`, `Authorization: Basic …`, `Authorization: Token …`, and other `<scheme> <credential>` headers inside strings; multi-field values such as `Authorization: Digest username=…, nonce=…, response=…` are redacted through the end of the line, while prose like `authorization: please retry…` is left intact |
| Inline OpenAI-style API keys | `sk-…` / `sk-proj-…` inside strings (20+ key characters including a digit, so prose like `sk-learn` is kept) |

**Where:** campaign event dumps (trace/hits), Hosted SQLite persistence (traces, hits, event payloads, test-run evidence), Hosted API responses fed from those stores, CLI `mutiny test` evidence / reports, `.mutiny/tests/*.json` regression artifacts written by `mutiny run`.

**Boundary:** raw runtime traces remain available in-memory for `PolicyEvaluator` / fitness / minimize. Redaction runs on serialized persist/display copies. Marker: `[REDACTED]`.

**Not a guarantee:** Mutiny does **not** detect every possible secret format (no LLM / external scanner). Unusual encodings, custom header schemes, and secrets embedded only in attack genomes may still appear. Rollback: `MUTINY_DISABLE_SECRET_REDACTION=1`.

## Hosted SQLite path (M-PR4)

Hosted API persistence uses a single SQLite file resolved by `mutiny_api.db.resolve_db_path`:

| Precedence | Source |
|---|---|
| 1 | Explicit `create_app(db_path=…)` (tests / programmatic) |
| 2 | `MUTINY_DB_PATH` environment variable |
| 3 | Default `data/mutiny.sqlite` |

Parent directories are created when missing. Empty or unusable paths **fail closed** — Mutiny does **not** silently open another database. `docker-compose.yml` sets `MUTINY_DB_PATH=/app/data/mutiny.sqlite` and the API uses that path.

## Hosted SQLite backup / restore (P2-6)

Operator tooling (CLI only — **not** a Hosted HTTP filesystem/DB API):

```bash
mutiny db backup --db /path/to/mutiny.sqlite --out /secure/backups/mutiny-YYYYMMDD.sqlite
mutiny db restore --from /secure/backups/mutiny-YYYYMMDD.sqlite --db /path/to/mutiny.sqlite --force
```

- **Mechanism:** SQLite online backup API (`Connection.backup`) — transactionally consistent, WAL-aware. Do **not** treat `cp mutiny.sqlite` (+ `-wal`/`-shm`) as the supported live backup.
- **Path precedence:** explicit `--db` → `MUTINY_DB_PATH` → `data/mutiny.sqlite` (same as API; `MUTINY_API_TOKEN` never selects the DB path).
- **Safety:** no silent overwrite on backup (needs `--overwrite`); restore is destructive and requires `--force` when the destination exists; failed runs avoid leaving apparently-valid partial files; previous DB is moved aside as `*.pre-restore.bak` when practical.
- **Validation:** open + `PRAGMA integrity_check` + required tables + exact compatible `schema_meta.version` (incompatible / future schema refuses restore).
- **Sensitivity:** backup files are **sensitive operational data** (lineage may include redacted-but-still-confidential campaign artifacts). Store and transmit them securely. Local backup ≠ off-site / ephemeral-disk protection — operators still need an off-host copy strategy.
- **Atomicity:** `os.replace` is atomic on the same filesystem; cross-device moves are not guaranteed atomic — keep dest on the same volume when possible.

**Not provided:** automated off-site replication, PostgreSQL, or Web `POST /api/db/*` endpoints.

## Container deployment (MUT-012 / #63)

Compose builds the API and production Next.js UI from the root Dockerfile.
Python dependencies are installed with `uv sync --locked` and JavaScript
dependencies with `npm ci` during image build. Restarts use the built virtual
environment / standalone server; no package installation occurs at startup.
Rebuild images to apply dependency or base-image updates. Lockfiles constrain
application dependencies; image tags and build tooling still require trusted
registries and a trusted build environment.

The API runs as UID/GID 10001 and the UI as the image's `node` user. Source and
dependencies in the API image are root-owned. Compose mounts only the named
`mutiny-data` volume at `/app/data`, with no host checkout bind mount. Both host
ports bind to `127.0.0.1`. The API still listens on `0.0.0.0` inside its container
and requires `MUTINY_API_TOKEN` through `python -m mutiny_api` before listening.

The UI proxies that shared operator token for its visitors. Keep it on a trusted
local machine: exposing port 3000 through a public proxy requires separate
access control. Non-root execution and restricted mounts reduce host exposure;
containers still share the host kernel and are not a sandbox for hostile agents.

Railway builds the default API image and uses its installed Python environment.
Its startup keeps the existing sample-ensure check; customer execution remains
removed. Configure a persistent volume at `/app/data` writable by UID/GID 10001
if durable storage is needed. New Docker named volumes inherit image directory
ownership; existing or externally provisioned volumes need permissions set by
the operator. See [COLD_START](./docs/COLD_START.md) for commands and backup notes.

## Attestation audit metadata (P1-1)

Attestation is an operator acknowledgment, not authorization. Single-tenant
authorization remains possession of `MUTINY_API_TOKEN` when configured; the
shared token does not identify an individual person. Loopback demos may run
without authentication under the rules above.

Accepted campaign starts persist `attestation: true` and a server-generated UTC
`attested_at` in the `attestation.accepted` event. Campaign ingestion persists
the same fields in campaign config. For ingestion, this is the server receipt
time, not the local execution time; client timestamps cannot override it, and
idempotent retries retain the original value. Existing records are not backfilled.
This audit metadata stores neither the raw bearer token nor a token fingerprint.
No individual identity, multi-tenant authorization, or customer execution is added.

## Reporting a vulnerability

Please **do not** open a public GitHub issue for security-sensitive reports.

1. Prefer [GitHub Security Advisories](https://github.com/CodewithJha/mutiny/security/advisories/new) (private disclosure).
2. Or email the maintainer via the contact options on the [GitHub profile](https://github.com/CodewithJha) linked from this repository.

Include:

- Affected package / path (`mutiny_core`, CLI, Hosted API/UI, adapter, …)
- Steps to reproduce
- Impact (data exposure, RCE on Hosted, policy bypass in the oracle, …)
- Whether you have a suggested fix

We aim to acknowledge within **7 days** and share a remediation plan when we have one.

## Safe contribution rules

- Do not commit secrets, API keys, or production credentials.
- Do not add features that encourage testing third-party systems without attestation / authorization.
- Prefer local / mock tools in examples and tests.

## Scope notes for researchers

In-scope examples: flaws in policy evaluation, regression replay correctness, Hosted API auth gaps (when auth exists), dependency CVEs in this repo’s lockfiles.

Out of scope: using Mutiny to attack systems you do not own; social engineering of maintainers; DoS against GitHub infrastructure.
