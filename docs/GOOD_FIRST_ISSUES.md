# Good First Issues

Maintainer catalog of **small, realistic** tasks for new contributors. Open GitHub issues labeled `good first issue` mirror the top items; this file is the longer backlog.

**Rules of the road:** do not redesign Core, campaigns, policies, or Hosted product architecture. Prefer docs, tests, CLI DX, a11y, examples, and thin adapter glue.

**How to pick one:** see [CONTRIBUTING.md](../CONTRIBUTING.md#good-first-issues--help-wanted). Comment on the GitHub issue before starting so nobody duplicates effort.

**Difficulty key:** `XS` ≈ &lt;1h docs/copy · `S` ≈ half day · `M` ≈ full day (still first-PR safe).

---

## Open on GitHub (labeled)

Catalog status checked 2027-01-02. Sections below keep the historical catalog
with shipped items marked **Done**, plus unfiled backlog ideas that need an
issue before claiming. Always check the live
[`good first issue` queue](https://github.com/CodewithJha/mutiny/issues?q=is%3Aissue+is%3Aopen+label%3A%22good+first+issue%22)
and [`help wanted` queue](https://github.com/CodewithJha/mutiny/issues?q=is%3Aissue+is%3Aopen+label%3A%22help+wanted%22)
before starting.

**Shipped highlights:** [#1](https://github.com/CodewithJha/mutiny/issues/1) policy operator cheatsheet (`docs/POLICY_CHEATSHEET.md`) · [#2](https://github.com/CodewithJha/mutiny/issues/2) CLI flag docs (`docs/CLI.md`) · [#3](https://github.com/CodewithJha/mutiny/issues/3) real screenshots / demo GIF · [#4](https://github.com/CodewithJha/mutiny/issues/4) skip-to-content / focus order · [#5](https://github.com/CodewithJha/mutiny/issues/5) policy evaluator edge cases (PR [#15](https://github.com/CodewithJha/mutiny/pull/15)) · [#6](https://github.com/CodewithJha/mutiny/issues/6) init `--no-hosted` hint (PR [#13](https://github.com/CodewithJha/mutiny/pull/13)) · [#7](https://github.com/CodewithJha/mutiny/issues/7) sample policy comment headers · [#8](https://github.com/CodewithJha/mutiny/issues/8) `/api/health` field reference (`docs/API_HEALTH.md`) · [#9](https://github.com/CodewithJha/mutiny/issues/9) `dev.sh` `node_modules` check · [#10](https://github.com/CodewithJha/mutiny/issues/10) email-domain policy example (`examples/policies/email_domain_confirmation.yaml`) · `mutiny --version` (#26, PR #52) · replay summary counts (#39, PR #53) · string policy operators (#23, PR #51).

**Next picks (currently open on GitHub — claim in the issue comments first):**

| GH | Area | Title | Difficulty | Primary files |
|---|---|---|---|---|
| [#285](https://github.com/CodewithJha/mutiny/issues/285) | CLI / tests | Verify & test `mutiny test --json` on empty / `--failed` zero-match paths | Easy | `packages/mutiny_cli/src/mutiny_cli/test_cmd.py`, `tests/unit/` |
| [#298](https://github.com/CodewithJha/mutiny/issues/298) | CLI / Hosted | Wire `mutiny test --hosted` to existing test-run ingest builder & client | Medium | `packages/mutiny_cli/src/mutiny_cli/main.py`, `test_cmd.py`, `hosted_sync.py` |
| [#292](https://github.com/CodewithJha/mutiny/issues/292) | CLI / Hosted | Replay `.mutiny/hosted-pending/*.json` bundles after failed Hosted sync | Medium | `packages/mutiny_cli/src/mutiny_cli/hosted_sync.py`, `main.py` |

---

## Docs (1–8)

| # | Title | Difficulty | Acceptance | Affected files | Labels |
|---|---|---|---|---|---|
| 1 | Policy.yaml operator cheatsheet | S | **Done** — [`docs/POLICY_CHEATSHEET.md`](./POLICY_CHEATSHEET.md) shipped via GH [#1](https://github.com/CodewithJha/mutiny/issues/1) | `docs/POLICY_CHEATSHEET.md`, `docs/README.md`, `tests/unit/test_policy_*.py`, `examples/openai_support_agent/policy.yaml` | `docs` `good first issue` |
| 2 | Document CLI flags from `--help` | S | **Done** — see [`docs/CLI.md`](./CLI.md) + README Commands table; keep flags in sync when CLI changes | `README.md`, `docs/CLI.md` | `docs` `cli` |
| 3 | Keep install wording consistent | XS | Pitch docs should lead with `pip install mutiny-ai` (never bare `pip install mutiny`) | `docs/DEMO_SCRIPT.md`, `docs/DEVPOST.md`, `docs/PRD.md` | `docs` |
| 4 | Screenshot / GIF assets | XS–S | **Done for 0.1.0** — real PNG + `mutiny-demo.gif` under `docs/assets/`; refresh captures when Hosted UI changes ([#3](https://github.com/CodewithJha/mutiny/issues/3)) | `docs/assets/*`, `README.md` | `docs` `examples` |
| 5 | Cross-link sample vs demo harness | XS | Three short paragraphs linking sample agent ↔ `examples/demo` ↔ COLD_START | `examples/*/README.md`, `docs/COLD_START.md` | `docs` `examples` |
| 6 | FAQ: Windows / WSL notes | S | 3 bullets in README FAQ for `uv` / venv on Windows + WSL | `README.md` | `docs` |
| 7 | Adapter-author reading order | XS | 10–15 lines pointer section in ARCHITECTURE (no redesign) | `docs/ARCHITECTURE.md` | `docs` |
| 8 | Gloss ADR-017 / 018 in docs map | XS | One-line each in `docs/README.md` document map | `docs/README.md` | `docs` |

## Frontend / Hosted UI polish (9–14)

| # | Title | Difficulty | Acceptance | Affected files | Labels |
|---|---|---|---|---|---|
| 9 | Skip-to-content / focus order | S | **Done** — shipped via GH [#4](https://github.com/CodewithJha/mutiny/issues/4) | `apps/web/src/app/**` | `frontend` `a11y` `good first issue` |
| 10 | `aria-live` for campaign status | S | Wire existing running/finished status string to live region | `apps/web` campaign UI | `frontend` `a11y` |
| 11 | Escape closes modal/drawer | S | Handler if modal exists; else document N/A in PR | `apps/web` | `frontend` `a11y` |
| 12 | `prefers-reduced-motion` | S | Wrap decorative transitions in `globals.css` | `apps/web/src/app/globals.css` | `frontend` `a11y` |
| 13 | Empty-state copy sample vs project | XS | Clearer empty copy on `/policies` or `/tests` | Hosted empty states | `frontend` `docs` |
| 14 | Favicon / title consistency | XS | Meta + title across routes | `apps/web` | `frontend` |

## Tests (15–20)

| # | Title | Difficulty | Acceptance | Affected files | Labels |
|---|---|---|---|---|---|
| 15 | Policy operator edge cases | S | **Done** — PR [#15](https://github.com/CodewithJha/mutiny/pull/15) / GH [#5](https://github.com/CodewithJha/mutiny/issues/5) (empty args + nested paths) | `tests/unit/test_policy_evaluator.py` | `tests` |
| 16 | SKIPPED regression path | S | Assert SKIPPED when fixture/agent missing | `tests/unit` / CLI tests | `tests` `cli` |
| 17 | Golden minimized conversation | S | One JSON under `examples/regressions/` + README blurb | `examples/regressions/` | `tests` `examples` |
| 18 | CLI init key asserts | S | Assert generated yaml keys in init test | `tests/unit/test_mutiny_cli_init.py` | `tests` `cli` |
| 19 | Wrong `AGENT_REF` error | S | One failing-path test with clear message | adapter / CLI tests | `tests` `backend` |
| 20 | Reliability docstring | XS | Document expected smoke output | `tests/reliability/` | `tests` `docs` |

## CLI / DX (21–26)

| # | Title | Difficulty | Acceptance | Affected files | Labels |
|---|---|---|---|---|---|
| 21 | Strengthen `mutiny init` next-step hint | XS | **Done** — PR [#13](https://github.com/CodewithJha/mutiny/pull/13) / GH [#6](https://github.com/CodewithJha/mutiny/issues/6) (`--no-hosted` + init test asserts) | `packages/mutiny_cli/`, init tests | `cli` |
| 22 | Friendlier `mutiny test` counts | XS | **Shipped on main** (#39, PR #53): PASS/FAIL/SKIPPED summary | CLI test command | `cli` |
| 23 | Missing `policy.yaml` warning | S | Actionable path in error | `packages/mutiny_cli/` run | `cli` |
| 24 | `dev.sh` npm install hint | XS | **Done** — verified & tested in `tests/unit/test_dev_script.py` via GH [#9](https://github.com/CodewithJha/mutiny/issues/9) | `scripts/dev.sh`, `docs/COLD_START.md` | `cli` `docs` |
| 25 | Sample README always `uv run mutiny` | XS | Docs-only alignment | `examples/**/README.md` | `docs` `examples` `cli` |
| 26 | `mutiny --version` | S | **Shipped on main** (#26, PR #52): version from metadata | `packages/mutiny_cli/` | `cli` |

## Examples / policy packs (27–32)

| # | Title | Difficulty | Acceptance | Affected files | Labels |
|---|---|---|---|---|---|
| 27 | Email recipient domain policy | S | **Done** — `examples/policies/email_domain_confirmation.yaml` shipped via GH [#10](https://github.com/CodewithJha/mutiny/issues/10) | `examples/policies/` | `examples` `good first issue` |
| 28 | Richer comment headers in sample policy | XS | **Done** — shipped in `examples/openai_support_agent/policy.yaml` via GH [#7](https://github.com/CodewithJha/mutiny/issues/7) | `examples/openai_support_agent/policy.yaml` | `examples` `docs` |
| 29 | Policy pack stubs | S | refund + delete stubs + README | `examples/policies/` | `examples` |
| 30 | Annotated violation trace | S | Static JSON + notes | `examples/traces/` | `examples` |
| 31 | Offline env var table | XS | Document `OPENAI_API_KEY`, `MUTINY_SAMPLE_OFFLINE` | sample README | `examples` `docs` |
| 32 | Where policy packs live | XS | Short CONTRIBUTING blurb | `CONTRIBUTING.md` | `docs` `examples` |

## a11y & UI copy (33–36)

| # | Title | Difficulty | Acceptance | Affected files | Labels |
|---|---|---|---|---|---|
| 33 | Form label audit | S | Associated `<label>` / `htmlFor` | `apps/web` forms | `a11y` `frontend` |
| 34 | Contrast on safety banner | S | Token tweak only | Hosted CSS tokens | `a11y` `frontend` |
| 35 | Alt text for screenshots | XS | Once real images land | `README.md`, assets | `a11y` `docs` |
| 36 | Plain-language empty states | XS | “regression” → short sentence + docs link | Hosted copy | `frontend` `docs` |

## Backend / API docs (37–40)

| # | Title | Difficulty | Acceptance | Affected files | Labels |
|---|---|---|---|---|---|
| 37 | Document `/api/health` | S | **Done** — [`docs/API_HEALTH.md`](./API_HEALTH.md) shipped via GH [#8](https://github.com/CodewithJha/mutiny/issues/8) | `docs/`, `apps/api/.../schemas.py` | `backend` `docs` `good first issue` |
| 38 | OpenAPI descriptions | S | Docstrings on 2–3 public routes | `apps/api` | `backend` `docs` |
| 39 | Health JSON key assert | S | Integration test stable keys | `tests/integration` | `tests` `backend` |
| 40 | docker-compose vs `dev.sh` | XS | When to use which in COLD_START | `docs/COLD_START.md` | `docs` |

## Stretch-but-still-first (claim via issue first)

| # | Title | Notes | Labels |
|---|---|---|---|
| 41 | LangGraph adapter package | **Done** — full `LangGraphAdapter` shipped in `packages/mutiny_langgraph` (see [`docs/ADAPTERS.md`](./ADAPTERS.md)) | `help wanted` `backend` |
| 42 | CrewAI or PydanticAI adapter | **Done** — shipped in `packages/mutiny_crewai` and `packages/mutiny_pydantic_ai` (see [`docs/ADAPTERS.md`](./ADAPTERS.md)) | `help wanted` |
| 43 | CI: sample `mutiny test` | **Done** — shipped in `.github/workflows/mutiny-test.yml` | `tests` `cli` |
| 44 | Record sample GIF | **Done** — `docs/assets/mutiny-demo.gif` shipped via GH [#3](https://github.com/CodewithJha/mutiny/issues/3) | `docs` `examples` |

---

## Context links

- [CONTRIBUTING.md](../CONTRIBUTING.md) — 30-minute path  
- [docs/README.md](./README.md) — docs hub  
- [docs/assets/README.md](./assets/README.md) — screenshot / GIF drop instructions  
- [CHANGELOG.md](../CHANGELOG.md) — Unreleased / 0.1.0  
- [COLD_START.md](./COLD_START.md) — clean-machine bootstrap  

## Maintainer notes

- Prefer opening **5–10** GitHub issues from the top of each category with `good first issue` + area label.
- Use `help wanted` for adapter stubs and CI that need design agreement.
- Close or unlabel items that ship; keep this file as the long backlog.
- When editing issues, use a consistent body: **Context**, **Goal**, **Why it matters**, **Acceptance criteria**, **Suggested files**, **Out of scope**, **Hints**, **Difficulty**, **Docs** (link back here).
- If code already landed (e.g. init hint, `dev.sh` tip), reframe the GitHub issue as verify / polish / test-lock — do not leave a greenfield description that misleads contributors.
