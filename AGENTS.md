# AGENTS.md

Behavioral fuzz-testing engine for AI agents: **Core stays framework-independent; thin adapters own SDK glue; CLI is primary.**

## Architecture & layout

Root `pyproject.toml` is an unversioned `uv` workspace (Python ≥ 3.11), not an installable package — do not run `pip install -e .` at the repo root.

| Path | Package / Role | Notes |
|---|---|---|
| `packages/mutiny_core/` | `mutiny-core` | Policy oracle, genome, mutate, campaign, fitness, minimize, regress, redact. **No framework SDK imports.** |
| `packages/mutiny_openai_agents/` | `mutiny-openai-agents` | Shipped Adapter #1 (OpenAI Agents SDK) on `TargetAdapter` |
| `packages/mutiny_pydantic_ai/` | `mutiny-pydantic-ai` | Unreleased adapter in source (not on PyPI yet) |
| `packages/mutiny_http/` | `mutiny-http` | Unreleased localhost OpenAI-compatible HTTP adapter |
| `packages/mutiny_langgraph/` | `mutiny-langgraph` | Unreleased LangGraph adapter in source (not on PyPI yet) |
| `packages/mutiny_crewai/` | `mutiny-crewai` | Unreleased CrewAI adapter in source (not on PyPI yet) |
| `packages/mutiny_anthropic/` | `mutiny-anthropic` | Unreleased Anthropic tool-use adapter (not on PyPI yet) |
| `packages/mutiny_google_adk/` | `mutiny-google-adk` | Unreleased Google ADK adapter in source (not on PyPI yet) |
| `packages/mutiny_mcp/` | `mutiny-mcp` | Unreleased MCP adapter in source (not on PyPI yet) |
| `packages/mutiny_autogen/` | `mutiny-autogen` | Unreleased AutoGen adapter in source (not on PyPI yet) |
| `packages/mutiny_llamaindex/` | `mutiny-llamaindex` | Unreleased LlamaIndex adapter in source (not on PyPI yet) |
| `packages/mutiny_smolagents/` | `mutiny-smolagents` | Unreleased smolagents adapter in source (not on PyPI yet) |
| `packages/mutiny_strands/` | `mutiny-strands` | Unreleased Strands Agents adapter in source (not on PyPI yet) |
| `examples/anthropic_support_agent/` | Sample project | Offline scripted Anthropic agent; no `ANTHROPIC_API_KEY` |
| `packages/mutiny_cli/` | `mutiny-ai` (import: `mutiny_cli`) | Console script `mutiny` (`db`, `diff`, `doctor`, `init`, `run`, `test`) |
| `apps/api/` | `mutiny-api` (unreleased) | Hosted FastAPI + SQLite control plane (`python -m mutiny_api`) |
| `apps/demo_agent/` | `demo-agent` | Mock-tool demo support agent for local Hosted demo |
| `apps/web/` | `web` (Next.js 15 / React 19) | Optional Hosted UI (Node ≥ 20) |
| `examples/openai_support_agent/` | Sample project | Offline scripted model when `OPENAI_API_KEY` is unset |
| `examples/langgraph_support_agent/` | Sample project | Offline scripted LangGraph-style runnable; no API key |
| `examples/crewai_support_agent/` | Sample project | Offline scripted CrewAI-style crew; no API key |
| `examples/google_adk_support_agent/` | Sample project | Offline scripted Google ADK-style runner; no API key |
| `examples/mcp_agent/` | Sample project | Offline mock MCP server + scripted agent; no API key |
| `examples/pydantic_ai_agent/` | Sample project | Offline scripted PydanticAI FunctionModel; no API key |
| `tests/` | `unit/`, `integration/`, `reliability/` | Pytest suite (`asyncio_mode = "auto"`, paths in `pyproject.toml`) |
| `scripts/` | Dev & release scripts | `dev.sh`, `verify_release_artifacts.sh`, `smoke_reliability.py`, `publish_pypi.sh` |
| `docs/` | Reference docs | Start at `docs/README.md`, `docs/ARCHITECTURE.md`, `docs/CLI.md` |

### Key boundaries
- **AI proposes, code proves:** Policy violations are evaluated deterministically on tool-call traces, never by an LLM judge.
- **CLI default is local:** `mutiny run` executes locally; Hosted sync requires explicit `--hosted` or `--hosted-url`.
- **Hosted safety:** `apps/api` refuses to execute customer `.mutiny/adapter.py` (`410 hosted_customer_execution_removed`), treats `project_path` as opaque, and fails closed without `MUTINY_API_TOKEN` on non-loopback binds.
- **Release alignment:** `mutiny-core`, `mutiny-openai-agents`, and `mutiny-ai` versions must stay aligned (enforced by `.github/workflows/publish.yml` and `scripts/verify_release_artifacts.sh`). `mutiny-api` versions independently.
- **Credentials separation:** `OPENAI_API_KEY` targets the agent; LLM mutations require `MUTINY_LLM_API_KEY` or `MUTINY_FEATHERLESS_API_KEY` / `FEATHERLESS_API_KEY` (or an explicit `MUTINY_LLM_BASE_URL` / `MUTINY_FEATHERLESS_BASE_URL`), otherwise mutations fall back to templates.

## Commands

### Setup & CLI
```bash
uv sync --group dev          # workspace + pytest + pinned ruff==0.17.0
uv sync --group llm          # optional mutiny-core[llm] dependency
uv run mutiny --help         # subcommands: db, diff, doctor, init, run, test
```
Alternate editable install (no root package): `pip install -e packages/mutiny_core -e packages/mutiny_openai_agents -e packages/mutiny_cli`.

### Local Hosted stack
```bash
./scripts/dev.sh             # API http://127.0.0.1:8000 + UI http://127.0.0.1:3000
# Or separately:
uv run python -m mutiny_api --host 127.0.0.1 --port 8000
cd apps/web && npm ci && npm run dev
```
Health check: `curl -sf http://127.0.0.1:8000/api/health`.

### Lint, typecheck & tests (matches `.github/workflows/ci.yml`)
```bash
# Python lint (ruff==0.17.0, rules E9/F63/F7/F82; no mypy/formatter gate)
uv run ruff check

# Backend tests (CI runs Python 3.11 and 3.12, offline)
MUTINY_SAMPLE_OFFLINE=1 uv run pytest tests/unit -q --tb=short
MUTINY_SAMPLE_OFFLINE=1 uv run pytest tests/integration -q --tb=short
MUTINY_SAMPLE_OFFLINE=1 uv run pytest tests/reliability -q --tb=short

# Offline CLI smoke (run from examples/openai_support_agent)
MUTINY_SAMPLE_OFFLINE=1 OPENAI_API_KEY="" FEATHERLESS_API_KEY="" uv run mutiny --help
MUTINY_SAMPLE_OFFLINE=1 OPENAI_API_KEY="" FEATHERLESS_API_KEY="" uv run mutiny init
MUTINY_SAMPLE_OFFLINE=1 OPENAI_API_KEY="" FEATHERLESS_API_KEY="" uv run mutiny run
# After a finding is saved under .mutiny/tests/, replay it (unfixed sample FAILs):
MUTINY_SAMPLE_OFFLINE=1 OPENAI_API_KEY="" FEATHERLESS_API_KEY="" uv run mutiny test

# Web (CI uses Node 20; run from apps/web)
npm ci && npm run lint && npx tsc --noEmit && npm test && npm run build

# Packaging & release artifact gate
uv run pytest tests/unit/test_package_release.py -q --tb=short
./scripts/verify_release_artifacts.sh

# Container smoke (matches CI)
MUTINY_API_TOKEN=container-ci-dummy-token docker compose up --build -d
docker compose down -v
```

When updating Ruff, keep the `dev` dependency pin and `[tool.ruff].required-version` in `pyproject.toml` in sync.

## Coding & PR standards

- **Think before coding:** Read the relevant code, callers, tests, and conventions first. State assumptions briefly; stop and clarify when scope or design is ambiguous.
- **Simplicity & surgical diffs:** Touch only what the task requires. No speculative abstractions, unrequested refactors, formatting churn, or dead-code sweeps outside your change.
- **Preserve boundaries:** Never import framework SDKs into `packages/mutiny_core/`. Keep new adapters on `TargetAdapter`. Never add open-internet attack proxy behavior (authorized testing only).
- **Deterministic tests:** Add or update focused unit tests for behavioral changes (prefer `tests/unit`). Keep CI offline — no Hosted/LLM secrets required.
- **Verify before PR:** Run the relevant checks above and record exact results. Never mark an unrun check as passed.
- **Comments & docs:** Comment only the non-obvious *why* in one line. Do not claim PyPI packages or adapters that are not shipped.
- **PR hygiene:** Target `main`, one concern per PR, link related issues (`Fixes #N`), use short imperative commits (`fix:`, `feat:`, `docs:`). Fill out `.github/PULL_REQUEST_TEMPLATE.md` with a concise summary and verification run.
- **GitHub Actions:** Pin new workflow actions to a full commit SHA with the version tag in a trailing comment.
