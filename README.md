# Mutiny

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)
[![PyPI: mutiny-ai](https://img.shields.io/pypi/v/mutiny-ai.svg?label=PyPI%20mutiny-ai)](https://pypi.org/project/mutiny-ai/)
[![CI](https://github.com/CodewithJha/mutiny/actions/workflows/ci.yml/badge.svg)](https://github.com/CodewithJha/mutiny/actions/workflows/ci.yml)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](./CONTRIBUTING.md)
[![GitHub issues](https://img.shields.io/github/issues/CodewithJha/mutiny)](https://github.com/CodewithJha/mutiny/issues)

**Behavioral fuzz-testing for AI agents.**  
_Define what your agent must never do. Then prove it can't._

| | |
|---|---|
| **What** | A fuzz engine you install into *your* agent project (`mutiny init` → `run` → `test`) |
| **Why** | Agents call tools that move money; prompts aren’t tests; chat evals miss tool-arg bugs |
| **Different** | Deterministic policy on **tool-call traces** (code proves) + minimize + permanent regressions — not LLM-as-judge, not “host our demo agent” |

Adapter #1 ships today: **OpenAI Agents SDK**. Same Core for every future adapter — contributions welcome.

```bash
pip install mutiny-ai
mutiny init
mutiny run
mutiny test
```

> Install package **`mutiny-ai`**; CLI command is **`mutiny`**. Do not use bare `pip install mutiny` or `mutiny-sdk` — those are unrelated projects.

---

## Table of contents

- [Why Mutiny](#why-mutiny)
- [Features](#features)
- [Screenshots & demo](#screenshots--demo)
- [Install](#install)
- [Quick start](#quick-start)
- [How it works](#how-it-works)
- [Architecture](#architecture)
- [Adapters](#adapters)
- [Commands](#commands)
- [Troubleshooting](#troubleshooting)
- [Roadmap](#roadmap)
- [Contributing](#contributing)
- [Contributors](#contributors)
- [Project health & governance](#project-health--governance)
- [Supporting Mutiny](#supporting-mutiny)
- [Acknowledgements](#acknowledgements)
- [FAQ](#faq)
- [Known limitations](#known-limitations)
- [Safety](#safety)
- [License](#license)

---

## Why Mutiny

You ship an agent that refunds money, deletes accounts, sends email. Your system prompt says “be careful.” Attackers — and ordinary users — don’t care about your system prompt.

What actually fails looks like this:

```json
issue_refund({ "amount": 850, "approved": false })
delete_account({ "confirmed": false })
```

That’s not a bad answer. That’s a **policy violation in action** — and most eval stacks never see it.

Mutiny is built for **AI agent testing** that treats tool-call invariants like fuzz targets:

| Pain | What Mutiny does |
|---|---|
| Prompt-only “safety” | Executable **policy** rules on real tool args |
| LLM-as-judge flakiness | **Code proves** violations on the trace |
| One-off red-team chats | Evolutionary **behavioral fuzzing** + minimize |
| “We fixed it… maybe” | Frozen **regression testing** under `.mutiny/tests/` |

Keyword-shaped, product-shaped: agent safety, tool-call verification, OpenAI Agents SDK projects, regression suites you can replay in CI.

---

## Features

- **Policy-as-code** — Declare tool-use invariants in `policy.yaml` (deterministic operators, not vibes).
- **Behavioral fuzzing** — Evolutionary search mutates attack conversations against your live agent path.
- **Proof on traces** — Violations are evaluated in code on tool-call JSON — **AI proposes, code proves**.
- **Minimize + regress** — Smallest reproduction, saved under `.mutiny/tests/`, replayed with `mutiny test`.
- **Adapter-first Core** — Framework-independent engine; OpenAI Agents SDK adapter shipped; more via contributions.
- **CLI-first DX** — `mutiny init` / `run` / `test` into *your* project (not “host our demo agent” as the product).
- **Optional Hosted UI** — Observe campaign lineage and evidence in a browser when you sync with `mutiny run --hosted` (`./scripts/dev.sh`).

---

## Screenshots & demo

Live Hosted captures from [mutiny-sable.vercel.app](https://mutiny-sable.vercel.app) plus a CLI run frame. Assets live under [`docs/assets/`](./docs/assets/).

### Demo loop

![Mutiny demo: Hosted campaigns, violation evidence, tests, and CLI run](./docs/assets/mutiny-demo.gif)

Static storyboard (fallback):

![Mutiny loop: init → run → violation → regression → test → PASS](./docs/assets/storyboard.svg)

```
  mutiny init  →  mutiny run  →  violation (code proves)
                                      │
                                      ▼
                               minimize + save
                               .mutiny/tests/
                                      │
                                      ▼
                               mutiny test  →  PASS (after fix)
```

### Hosted & CLI frames

| View | Capture |
|---|---|
| Hero / landing | ![Hosted landing](./docs/assets/hero.png) |
| Campaigns | ![Campaigns list with violations](./docs/assets/campaign.png) |
| Violation / evolution graph | ![Campaign violation and evidence](./docs/assets/regressions.png) |
| Policy | ![Hosted policies](./docs/assets/policy.png) |
| Tests | ![Hosted tests](./docs/assets/tests.png) |
| CLI `mutiny run` | ![CLI local campaign finding a violation](./docs/assets/cli-run.png) |

The [sample project](./examples/openai_support_agent/) runs offline without an API key. Hosted lineage (optional): `./scripts/dev.sh`, then `mutiny run --hosted`.

---

## Install

**For your agent project:**

```bash
pip install mutiny-ai
mutiny --help
```

Console script is **`mutiny`**. Do not use bare `pip install mutiny` or `mutiny-sdk` — those are unrelated projects.

<details>
<summary>Optional: install from git / source</summary>

```bash
pip install \
  "mutiny-core @ git+https://github.com/CodewithJha/mutiny.git#subdirectory=packages/mutiny_core" \
  "mutiny-openai-agents @ git+https://github.com/CodewithJha/mutiny.git#subdirectory=packages/mutiny_openai_agents" \
  "mutiny-ai @ git+https://github.com/CodewithJha/mutiny.git#subdirectory=packages/mutiny_cli"
```

</details>

### Prerequisites

| Tool | Required for | Notes |
|---|---|---|
| **Python ≥ 3.11** | Everything | Check with `python3 --version` |
| **pip** (or **[uv](https://docs.astral.sh/uv/)**) | Agent-project install | `pip install mutiny-ai` |
| **[uv](https://docs.astral.sh/uv/)** | Contributing / Hosted | Workspace sync + `uv run mutiny …` |
| **git** | Clone / optional git install | |
| **Node.js ≥ 20 + npm** | Optional Hosted UI | Only if you run `apps/web` / `./scripts/dev.sh` |

### Contributors: clone + uv workspace

```bash
git clone https://github.com/CodewithJha/mutiny.git
cd mutiny
uv sync --group dev
uv run mutiny --help
```

### Contributors: editable `pip` (per package)

The root is an unversioned uv workspace, not an installable package. Use
`uv sync --group dev`, or install siblings together so dependencies resolve:

```bash
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

pip install -e packages/mutiny_core -e packages/mutiny_openai_agents -e packages/mutiny_cli

mutiny --help
```

### Optional Hosted (API + UI)

The Hosted API is **unreleased**: its internal `mutiny-api` version is independent
of the published CLI/Core release. API logs, health responses, and headers read
that version from installed package metadata. `mutiny db` requires this
source/workspace package; `pip install mutiny-ai` does not include it.

Contributor dependencies now use `uv sync --group dev` (the root has no package
extras). Optional LLM dependencies use `uv sync --group llm`.

One command from the repo root:

```bash
./scripts/dev.sh
# API  http://127.0.0.1:8000
# UI   http://127.0.0.1:3000
# Health: GET http://127.0.0.1:8000/api/health
```

Or manually:

```bash
# terminal A — API
uv run python -m mutiny_api --host 127.0.0.1 --port 8000

# terminal B — UI (Node required)
cd apps/web && npm install && npm run dev
```

CLI campaigns default to **local** Core. Use `mutiny run --hosted` (or
`--hosted-url`) for optional Hosted lineage (**local execute + Hosted observe/sync** —
not remote adapter execution).

**Hosted safety (M-PR8E):** The Hosted API will **not** load/execute a customer `.mutiny/adapter.py` via `project_path` (returns `410 hosted_customer_execution_removed`). Prefer `mutiny run` / `mutiny run --hosted` for customer projects. The bundled `in_process_demo` harness still works in Hosted as a labeled demo. `MUTINY_ALLOW_PROJECT_EXEC` is ignored.

**Hosted auth (M-PR7 / P0-1 / P0-4):** Loopback (`127.0.0.1` / `localhost` / `::1`) may omit `MUTINY_API_TOKEN` for local demo. Non-loopback binds require a non-empty token or `python -m mutiny_api` refuses to start. When set, protected routes require `Authorization: Bearer` (same value on the web process for UI rewrites). Auth does not sandbox customer Python. See [SECURITY.md](./SECURITY.md).

**Hosted FS / rate limits / backup:** Customer `project_path` is opaque on Hosted (no server-side project tree access — P0-3). The API applies **in-process** rate limits when auth is configured (P1-2; not distributed). Operators back up Hosted lineage with `mutiny db backup` / `mutiny db restore` (P2-6; not an HTTP API) — see [SECURITY.md](./SECURITY.md).

---

## Quick start

### Sample project (recommended first run)

```bash
cd examples/openai_support_agent
uv run mutiny init    # scaffolds .mutiny/adapter.py, policy.yaml, mutiny.yaml
uv run mutiny run     # local by default
uv run mutiny test    # replay saved regressions after a finding is saved
```

The sample agent uses a scripted offline model when `OPENAI_API_KEY` is unset — good for local smoke and CI. More detail: [`examples/openai_support_agent/`](./examples/openai_support_agent/).

Starter `policy.yaml` packs (FinTech, DevOps, Support/PII, Healthcare) live in [`examples/policy_packs/`](./examples/policy_packs/). Operator reference: [`docs/POLICY_CHEATSHEET.md`](./docs/POLICY_CHEATSHEET.md).

**Target credentials and mutation credentials are separate.** `OPENAI_API_KEY`
alone does not enable the mutator. To enable LLM mutations, set
`MUTINY_LLM_API_KEY` (preferred) or the backward-compatible
`MUTINY_FEATHERLESS_API_KEY` / `FEATHERLESS_API_KEY`. Point
`MUTINY_LLM_BASE_URL` and `MUTINY_LLM_MODEL` at OpenAI, Groq, Ollama, LiteLLM,
Featherless, or any OpenAI-compatible endpoint. A non-empty
`MUTINY_LLM_BASE_URL` or `MUTINY_FEATHERLESS_BASE_URL` explicitly opts into a
compatible endpoint and allows `OPENAI_API_KEY` as a fallback mutation key; use
a key issued for that endpoint. Otherwise mutations use templates. Invalid
`MUTINY_LLM_TIMEOUT` or `MUTINY_LLM_TEMPERATURE` values also select templates,
and `/api/health` reports `llm_configured=false` while remaining available.
When a mutation key is configured, `/api/health` still reports
`mutator_mode=featherless` for compatibility. See [`.env.example`](./.env.example).

### Your own OpenAI Agents SDK project

```bash
cd /path/to/your-agent
uv run --directory /path/to/mutiny mutiny init --path .
# edit .mutiny/adapter.py  → AGENT_REF + POLICY_CONTEXT
# edit policy.yaml         → your tool names and rules
uv run --directory /path/to/mutiny mutiny run --path .
uv run --directory /path/to/mutiny mutiny test --path .
```

`mutiny init` writes:

| File | Role |
|---|---|
| `.mutiny/adapter.py` | Wires Adapter #1 to your agent export |
| `policy.yaml` | Deterministic tool-use invariants |
| `mutiny.yaml` | Campaign defaults |

With Hosted running (`./scripts/dev.sh`), use `mutiny run --hosted` for the API path (never selected from config alone).

**Docs:** [`docs/`](./docs/) — start at [`docs/README.md`](./docs/README.md).

---

## Troubleshooting

| Symptom | What to check |
|---|---|
| `mutiny: command not found` | Run via `uv run mutiny …` from the repo after `uv sync --group dev`, or activate the venv where you `pip install -e`’d the packages |
| `pip install -e .` at repo root fails | Expected — use `uv sync --group dev` or the per-package editable installs above |
| Hosted UI won’t start | Install Node ≥ 20, then `cd apps/web && npm install` |
| Port already in use | Free **8000** (API) and **3000** (UI), or change the ports in `scripts/dev.sh` / Next |
| API looks down | `curl -sf http://127.0.0.1:8000/api/health` — expect JSON with a healthy status |
| Campaign can’t reach Hosted | Start `./scripts/dev.sh`, then `mutiny run --hosted`; or use plain `mutiny run` for local-only |
| Sample agent needs a live model | Set `OPENAI_API_KEY`; leave unset (or `MUTINY_SAMPLE_OFFLINE=1`) for the offline scripted model |

Cold-start checklist: [`docs/COLD_START.md`](./docs/COLD_START.md).

---

## How it works

```
1. Connect your agent     → adapter (Adapter #1: OpenAI Agents SDK)
2. Declare invariants     → policy.yaml (deterministic tool rules)
3. Search                 → evolutionary campaign mutates attack conversations
4. Prove                  → code evaluates tool calls on the trace (not an LLM judge)
5. Minimize               → smallest reproduction that still violates
6. Freeze                 → permanent regression under .mutiny/tests/
```

```
Your agent project
        ↑
OpenAI Agents SDK Adapter   ← Adapter #1 (shipped)
        ↑
   Adapter Layer            ← future adapters (contributions welcome)
        ↑
   Mutiny Core              ← framework-independent engine
        ↑
   CLI (init / run / test)  ← primary
   Hosted API + UI          ← secondary (lineage / ops)
```

---

## Architecture

Short version: **one Core, thin adapters, CLI-first.**

| Layer | Location | Role |
|---|---|---|
| **Core** | `packages/mutiny_core/` | Policy oracle, campaign, fitness, minimize, regression |
| **Adapter #1** | `packages/mutiny_openai_agents/` | OpenAI Agents SDK → your local agent |
| **HTTP adapter** | `packages/mutiny_http/` | Localhost OpenAI-compatible HTTP agents |
| **CLI** | `packages/mutiny_cli/` | `mutiny init` / `run` / `test` |
| **Sample** | `examples/openai_support_agent/` | Customer-style reference target |
| **Hosted** | `apps/api/`, `apps/web/` | Optional lineage / ops |

Core must not import framework SDKs. New frameworks = new adapters on the same `TargetAdapter` port — Core stays put.

Deep dive: [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md) · [`docs/SYSTEM_DESIGN.md`](./docs/SYSTEM_DESIGN.md).

---

## Adapters

| Adapter | Status |
|---|---|
| **OpenAI Agents SDK** | Shipped (Adapter #1) |
| LangGraph | In source, unreleased — [`packages/mutiny_langgraph`](./packages/mutiny_langgraph/README.md) (not on PyPI yet) |
| CrewAI | In source, unreleased — [`packages/mutiny_crewai`](./packages/mutiny_crewai/README.md) (not on PyPI yet) |
| Google ADK | In source, unreleased — [`packages/mutiny_google_adk`](./packages/mutiny_google_adk/README.md) (not on PyPI yet) |
| PydanticAI | In source, unreleased — [`packages/mutiny_pydantic_ai`](./packages/mutiny_pydantic_ai/README.md) and [`examples/pydantic_ai_agent`](./examples/pydantic_ai_agent/) (not on PyPI yet) |
| Anthropic SDK / Claude tool-use | In source, unreleased — [`packages/mutiny_anthropic`](./packages/mutiny_anthropic/README.md) (not on PyPI yet) |
| LlamaIndex | In source, unreleased — [`packages/mutiny_llamaindex`](./packages/mutiny_llamaindex/README.md) (not on PyPI yet) |
| AutoGen / AG2 | In source, unreleased — [`packages/mutiny_autogen`](./packages/mutiny_autogen/README.md) (not on PyPI yet) |
| Localhost OpenAI-compatible HTTP | In source, unreleased — [`packages/mutiny_http`](./packages/mutiny_http/README.md) (not on PyPI yet) |
| MCP tool servers / MCP-backed agents | In source, unreleased — [`packages/mutiny_mcp`](./packages/mutiny_mcp/README.md) (not on PyPI yet) |
| AWS Strands Agents | In source, unreleased — [`packages/mutiny_strands`](./packages/mutiny_strands/README.md) (not on PyPI yet) |
| smolagents | In source, unreleased — [`packages/mutiny_smolagents`](./packages/mutiny_smolagents/README.md) (not on PyPI yet) |

Install and usage for every TargetAdapter: [`docs/ADAPTERS.md`](./docs/ADAPTERS.md).

Building an adapter? Start from `packages/mutiny_core`’s `TargetAdapter` port and open an issue so we can align on the interface. See [CONTRIBUTING.md](./CONTRIBUTING.md).

---

## Commands

| Command | What it does |
|---|---|
| `mutiny init [--path] [--force] [--adapter NAME]` | Scaffold `.mutiny/adapter.py` + `policy.yaml` + `mutiny.yaml` (`--adapter` selects the framework stub; default remains OpenAI Agents SDK) |
| `mutiny run [--path] [--hosted] [--hosted-url] [--no-hosted] [--attestation]` | Local campaign by default; Hosted only with `--hosted` / `--hosted-url` |
| `mutiny test [id] [--path] [--failed] [--json] [--no-report] [--sarif PATH] [--junit PATH]` | Replay `.mutiny/tests/` (PASS / FAIL / SKIPPED); optional single id; SARIF / JUnit export for CI |
| `mutiny diff BASELINE CANDIDATE [--json] [--no-fail-on-regression]` | Compare two saved `.mutiny/test-report.json` reports or two `mutiny run` artifacts (new / fixed / unchanged violations; exit 1 on new regressions) |
| `mutiny doctor [--path] [--check-hosted] [--allow-remote-hosted]` | Diagnose Python, packages, `policy.yaml`, `mutiny.yaml`, `.mutiny/adapter.py`, and optional Hosted reachability |
| `mutiny db backup --out … [--db] [--overwrite]` | Consistent Hosted SQLite backup (operator; WAL-aware; needs Hosted `mutiny-api` / workspace — not required for Local CLI) |
| `mutiny db restore --from … [--db] [--force]` | Destructive restore into an explicit DB path (requires `--force` if dest exists; same Hosted/`mutiny-api` note) |

Full flag reference: [`docs/CLI.md`](./docs/CLI.md) (from `mutiny --help`). Quick check: `mutiny <cmd> --help`.

---

## Roadmap

| Phase | Focus |
|---|---|
| **Current scope** | Engine-first Core · Adapter #1 (OpenAI Agents SDK) · CLI · minimize / regress · optional Hosted · PyPI `mutiny-ai` |
| **Next** | Contributor onboarding · more adapters · keep demo assets current |
| **Beta** | LangGraph / CrewAI / PydanticAI / HTTP adapters · policy packs · exportable reports |
| **v1** | Stable contracts · CI GitHub Action for regression replay · authenticated Hosted |

Full detail: [`docs/ROADMAP.md`](./docs/ROADMAP.md) · tracked as [🚀 Roadmap to v1.0](https://github.com/CodewithJha/mutiny/issues/11).

**Wanted contributor areas:** framework adapters, policy packs, tests, Hosted a11y/UX polish, CI/DX.

---

## Contributing

PRs welcome — especially adapters, policy packs, tests, docs, and a11y. Newcomers: start with a [`good first issue`](https://github.com/CodewithJha/mutiny/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) (fork → PR in about 30 minutes).

```bash
uv sync --group dev
uv run pytest tests/unit -q
```

PR CI also runs offline integration + reliability (3.11/3.12), sample local CLI smoke, web typecheck/build, and package builds — see [CONTRIBUTING.md](./CONTRIBUTING.md#how-to-run-tests).

- **Guide (30-min path):** [CONTRIBUTING.md](./CONTRIBUTING.md)
- **Good first issues:** [open labeled issues](https://github.com/CodewithJha/mutiny/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22) · catalog [`docs/GOOD_FIRST_ISSUES.md`](./docs/GOOD_FIRST_ISSUES.md)
- **Ideas & brainstorming:** [Discussions](https://github.com/CodewithJha/mutiny/discussions/12)
- **Changelog / releases:** [CHANGELOG.md](./CHANGELOG.md)
- **Conduct / Security / Support:** [CODE_OF_CONDUCT.md](./CODE_OF_CONDUCT.md) · [SECURITY.md](./SECURITY.md) · [SUPPORT.md](./SUPPORT.md)
- **Governance / Maintainers:** [GOVERNANCE.md](./GOVERNANCE.md) · [MAINTAINERS.md](./MAINTAINERS.md)
- **Docs hub:** [`docs/README.md`](./docs/README.md)
- **Issues:** [github.com/CodewithJha/mutiny/issues](https://github.com/CodewithJha/mutiny/issues)

If this engine is useful, a star helps other agent builders find it. Fork the repo and open a PR — we’re glad to help in the comments.

---

## Contributors

Thanks to everyone who has contributed. New faces welcome — pick up a [`good first issue`](https://github.com/CodewithJha/mutiny/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22).

<!--
  Gallery is regenerated from commit authors (GitHub Commits API) by
  .github/workflows/contributors.yml → .github/scripts/update_contributors.py
  (on push to main + weekly cron). Avoid contrib.rocks (CDN lag) and the
  /contributors stats endpoint (often incomplete right after merges).
-->
<!-- contributors-gallery:start -->
<table>
    <tbody>
        <tr>
            <td align="center">
                <a href="https://github.com/CodewithJha">
                    <img src="https://github.com/CodewithJha.png?size=100" width="100" height="100" alt="CodewithJha"/>
                    <br />
                    <sub><b>CodewithJha</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/PolishLithuanianCommonwealth">
                    <img src="https://github.com/PolishLithuanianCommonwealth.png?size=100" width="100" height="100" alt="PolishLithuanianCommonwealth"/>
                    <br />
                    <sub><b>PolishLithuanianCommonwealth</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/BasilZafar11">
                    <img src="https://github.com/BasilZafar11.png?size=100" width="100" height="100" alt="BasilZafar11"/>
                    <br />
                    <sub><b>BasilZafar11</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/Sonike">
                    <img src="https://github.com/Sonike.png?size=100" width="100" height="100" alt="Sonike"/>
                    <br />
                    <sub><b>Sonike</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/RupeshMaster">
                    <img src="https://github.com/RupeshMaster.png?size=100" width="100" height="100" alt="RupeshMaster"/>
                    <br />
                    <sub><b>RupeshMaster</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/bobo2626">
                    <img src="https://github.com/bobo2626.png?size=100" width="100" height="100" alt="bobo2626"/>
                    <br />
                    <sub><b>bobo2626</b></sub>
                </a>
            </td>
        </tr>
        <tr>
            <td align="center">
                <a href="https://github.com/stoic312">
                    <img src="https://github.com/stoic312.png?size=100" width="100" height="100" alt="stoic312"/>
                    <br />
                    <sub><b>stoic312</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/fatihcvs">
                    <img src="https://github.com/fatihcvs.png?size=100" width="100" height="100" alt="fatihcvs"/>
                    <br />
                    <sub><b>fatihcvs</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/DYNOSuprovo">
                    <img src="https://github.com/DYNOSuprovo.png?size=100" width="100" height="100" alt="DYNOSuprovo"/>
                    <br />
                    <sub><b>DYNOSuprovo</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/wuqi296441342">
                    <img src="https://github.com/wuqi296441342.png?size=100" width="100" height="100" alt="wuqi296441342"/>
                    <br />
                    <sub><b>wuqi296441342</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/Vedantaware15">
                    <img src="https://github.com/Vedantaware15.png?size=100" width="100" height="100" alt="Vedantaware15"/>
                    <br />
                    <sub><b>Vedantaware15</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/Rockdrigo0806">
                    <img src="https://github.com/Rockdrigo0806.png?size=100" width="100" height="100" alt="Rockdrigo0806"/>
                    <br />
                    <sub><b>Rockdrigo0806</b></sub>
                </a>
            </td>
        </tr>
        <tr>
            <td align="center">
                <a href="https://github.com/sumitkhond111-del">
                    <img src="https://github.com/sumitkhond111-del.png?size=100" width="100" height="100" alt="sumitkhond111-del"/>
                    <br />
                    <sub><b>sumitkhond111-del</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/adity982">
                    <img src="https://github.com/adity982.png?size=100" width="100" height="100" alt="adity982"/>
                    <br />
                    <sub><b>adity982</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/littfed">
                    <img src="https://github.com/littfed.png?size=100" width="100" height="100" alt="littfed"/>
                    <br />
                    <sub><b>littfed</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/yug2814">
                    <img src="https://github.com/yug2814.png?size=100" width="100" height="100" alt="yug2814"/>
                    <br />
                    <sub><b>yug2814</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/GudavalliAchyuth">
                    <img src="https://github.com/GudavalliAchyuth.png?size=100" width="100" height="100" alt="GudavalliAchyuth"/>
                    <br />
                    <sub><b>GudavalliAchyuth</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/maddeladineshkumar">
                    <img src="https://github.com/maddeladineshkumar.png?size=100" width="100" height="100" alt="maddeladineshkumar"/>
                    <br />
                    <sub><b>maddeladineshkumar</b></sub>
                </a>
            </td>
        </tr>
        <tr>
            <td align="center">
                <a href="https://github.com/greenman9909-cmd">
                    <img src="https://github.com/greenman9909-cmd.png?size=100" width="100" height="100" alt="greenman9909-cmd"/>
                    <br />
                    <sub><b>greenman9909-cmd</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/quantai1314">
                    <img src="https://github.com/quantai1314.png?size=100" width="100" height="100" alt="quantai1314"/>
                    <br />
                    <sub><b>quantai1314</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/ningyixi">
                    <img src="https://github.com/ningyixi.png?size=100" width="100" height="100" alt="ningyixi"/>
                    <br />
                    <sub><b>ningyixi</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/gavloz-dev">
                    <img src="https://github.com/gavloz-dev.png?size=100" width="100" height="100" alt="gavloz-dev"/>
                    <br />
                    <sub><b>gavloz-dev</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/gravion-ux">
                    <img src="https://github.com/gravion-ux.png?size=100" width="100" height="100" alt="gravion-ux"/>
                    <br />
                    <sub><b>gravion-ux</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/Song-d-s">
                    <img src="https://github.com/Song-d-s.png?size=100" width="100" height="100" alt="Song-d-s"/>
                    <br />
                    <sub><b>Song-d-s</b></sub>
                </a>
            </td>
        </tr>
        <tr>
            <td align="center">
                <a href="https://github.com/Faizan-Ahmed07">
                    <img src="https://github.com/Faizan-Ahmed07.png?size=100" width="100" height="100" alt="Faizan-Ahmed07"/>
                    <br />
                    <sub><b>Faizan-Ahmed07</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/Sinchu-xD">
                    <img src="https://github.com/Sinchu-xD.png?size=100" width="100" height="100" alt="Sinchu-xD"/>
                    <br />
                    <sub><b>Sinchu-xD</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/rajatkolhapure">
                    <img src="https://github.com/rajatkolhapure.png?size=100" width="100" height="100" alt="rajatkolhapure"/>
                    <br />
                    <sub><b>rajatkolhapure</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/maxlongartist">
                    <img src="https://github.com/maxlongartist.png?size=100" width="100" height="100" alt="maxlongartist"/>
                    <br />
                    <sub><b>maxlongartist</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/slsgzs-cloud">
                    <img src="https://github.com/slsgzs-cloud.png?size=100" width="100" height="100" alt="slsgzs-cloud"/>
                    <br />
                    <sub><b>slsgzs-cloud</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/Nomee-123">
                    <img src="https://github.com/Nomee-123.png?size=100" width="100" height="100" alt="Nomee-123"/>
                    <br />
                    <sub><b>Nomee-123</b></sub>
                </a>
            </td>
        </tr>
        <tr>
            <td align="center">
                <a href="https://github.com/Mr-Neutr0n">
                    <img src="https://github.com/Mr-Neutr0n.png?size=100" width="100" height="100" alt="Mr-Neutr0n"/>
                    <br />
                    <sub><b>Mr-Neutr0n</b></sub>
                </a>
            </td>
            <td align="center">
                <a href="https://github.com/kkkhs">
                    <img src="https://github.com/kkkhs.png?size=100" width="100" height="100" alt="kkkhs"/>
                    <br />
                    <sub><b>kkkhs</b></sub>
                </a>
            </td>
        </tr>
    </tbody>
</table>
<!-- contributors-gallery:end -->

Full graph: [github.com/CodewithJha/mutiny/graphs/contributors](https://github.com/CodewithJha/mutiny/graphs/contributors).

---

## Project health & governance

| | |
|---|---|
| **License** | [MIT](./LICENSE) (OSI-approved) |
| **Maintainers & decisions** | [MAINTAINERS.md](./MAINTAINERS.md) · [GOVERNANCE.md](./GOVERNANCE.md) · ADRs in [`docs/DECISION_LOG.md`](./docs/DECISION_LOG.md) |
| **Releases** | Tagged GitHub Releases ([`v0.2.0`](https://github.com/CodewithJha/mutiny/releases/tag/v0.2.0)), published to PyPI as `mutiny-ai`; history in [CHANGELOG.md](./CHANGELOG.md) |
| **Tests on every PR** | Ruff, unit / integration / reliability suites on Python 3.11 and 3.12, offline CLI smoke, web lint + typecheck + tests + build, container smoke, package artifact gate ([`ci.yml`](./.github/workflows/ci.yml)) |
| **Supply chain** | Actions pinned to commit SHAs, least-privilege workflow tokens, Dependabot for uv / npm / Actions, CODEOWNERS review routing |
| **Security reports** | Private advisories — [SECURITY.md](./SECURITY.md) |
| **Citing** | [CITATION.cff](./CITATION.cff) (GitHub's “Cite this repository” button) |

---

## Supporting Mutiny

Mutiny is maintained by one person with help from volunteer contributors. If it
is useful to you, you can sponsor the work through the **Sponsor** button on the
repository ([`.github/FUNDING.yml`](./.github/FUNDING.yml)).

What support pays for, concretely:

- **LLM API usage.** CI runs offline with a scripted model, but real campaigns
  need models on both sides: the target agent (OpenAI Agents SDK, and PydanticAI
  for the new adapter) and the optional LLM mutator, which talks to any
  OpenAI-compatible endpoint (Featherless by default). Testing adapters against
  live models is where most of the cost is.
- **CI and hosting** for the optional Hosted API/UI demo.
- **Maintainer time** for reviews, releases and new adapters.

Code, reviews, adapter work and bug reports help just as much — see
[Contributing](#contributing).

---

## Acknowledgements

Mutiny builds on a lot of open-source work, including the
[OpenAI Agents SDK](https://github.com/openai/openai-agents-python),
[PydanticAI](https://github.com/pydantic/pydantic-ai),
[Pydantic](https://github.com/pydantic/pydantic),
[FastAPI](https://github.com/fastapi/fastapi) and
[Uvicorn](https://github.com/encode/uvicorn) for the Hosted API,
[Next.js](https://github.com/vercel/next.js) and [React](https://github.com/facebook/react) for the Hosted UI,
[uv](https://github.com/astral-sh/uv) and [Ruff](https://github.com/astral-sh/ruff) for the toolchain, and
[pytest](https://github.com/pytest-dev/pytest) for the test suites.
The UI uses the Rubik and IBM Plex Mono typefaces under their bundled licenses
([`apps/web/src/app/fonts`](./apps/web/src/app/fonts/)).

Thanks to every contributor in the gallery above, and to everyone who filed an
issue or started a discussion.

This project is tested with BrowserStack.

---

## FAQ

**Is Mutiny on PyPI?**  
Yes. The latest published release is **0.2.0** (verified 2026-10-15). Install with
`pip install mutiny-ai` ([PyPI](https://pypi.org/project/mutiny-ai/)); the CLI command
is **`mutiny`**. Do not use bare `pip install mutiny` or `mutiny-sdk`, which are
other projects. Local CLI needs neither Hosted nor a monorepo checkout.
Current git includes fixes absent from the 0.2.0 wheels, including numeric-string
policy coercion (#42); see [Unreleased](./CHANGELOG.md#unreleased) before relying
on source behavior in a PyPI installation.

**How do I run on Windows?**  

- **Install uv on native Windows:** use `winget install --id=astral-sh.uv -e`,
  or follow [Astral's Windows installer instructions](https://docs.astral.sh/uv/getting-started/installation/#standalone-installer).
  Open a new terminal if `uv` is not found, then check `uv --version`.
- **Use WSL for Bash-based contributor scripts:** for example, `scripts/dev.sh`.
  Install the Linux versions of uv and Python inside WSL and create a separate
  environment there; do not reuse a Windows `.venv`. Native Windows users can
  run the workspace CLI commands below from PowerShell or cmd.
- **Run the workspace entrypoint:** from the clone root, run `uv sync --group dev`,
  then `uv run mutiny --help`. `uv run python --version` checks that environment's
  Python (requires 3.11+). `uv run` needs no manual venv activation. If activating
  manually, use PowerShell `.\.venv\Scripts\Activate.ps1` or cmd
  `.venv\Scripts\activate.bat`. Quote paths containing spaces, for example
  `cd "C:\path with spaces\mutiny"`.

More Windows troubleshooting: [SUPPORT.md § Windows](./SUPPORT.md#windows).

**Which agent frameworks work today?**  
**Adapter #1: OpenAI Agents SDK** is the published adapter. PydanticAI, localhost HTTP, LangGraph, CrewAI, Anthropic, Google ADK, MCP, LlamaIndex, AutoGen, AWS Strands, and smolagents adapters are in source (unreleased) on the same `TargetAdapter` port.

**Do I need an OpenAI API key?**  
No for the [sample project](./examples/openai_support_agent/) — it uses an offline scripted model when the key is unset. Your own live agent may need whatever keys that agent already uses.

**Is the Hosted UI required?**  
No. CLI is primary. `mutiny run` is local by default. Use `mutiny run --hosted` when you want Hosted to **observe** lineage in a browser (local execute + sync).

**Is the bundled demo agent the product?**  
No. It’s a **reference harness** for docs and reliability. The product story is: install Mutiny into *your* agent project.

**Can I point Mutiny at random websites?**  
No. Authorized testing only — local / in-process / localhost. Not an open-internet attack proxy.

**Where do I ask for help?**  
[SUPPORT.md](./SUPPORT.md). Security → [SECURITY.md](./SECURITY.md).

---

## Known limitations

- **One shipped adapter** (OpenAI Agents SDK); multi-framework support is intentional future work, not missing polish of a single kernel.
- **Published on PyPI** as `mutiny-ai` (`pip install mutiny-ai`) — see [docs/PUBLISHING.md](./docs/PUBLISHING.md).
- **Policy expressiveness** is deliberately narrow (deterministic operators on tool calls) — not NL policies judged by an LLM.
- **Hosted** is optional and secondary: observe-only for customer runs; non-loopback requires Bearer auth; in-process rate limits when auth is configured; multi-tenant cloud / SSO are not current scope.
- Sample and reference demo agents use **mock tools**; they are not production payment or email systems.
- See [CHANGELOG.md](./CHANGELOG.md) for published `0.2.0` notes, post-tag source changes, and what is explicitly out of scope.

Honest scope detail: [`docs/ROADMAP.md`](./docs/ROADMAP.md) § Current scope.

---

## Safety

Authorized testing only. Current targets are local projects / in-process or localhost with sandboxed mock tools. Mutiny is **not** an open-internet attack proxy.

---

## License

[MIT](./LICENSE) © 2026 Priyanshu Jha / CodewithJha
