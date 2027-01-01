# Mutiny Documentation

**All project documentation lives here.** The [root README](../README.md) is the
public front door; this hub is the source of truth for product intent, architecture,
and contributor onboarding.

**Mutiny** is a behavioral fuzz-testing engine for AI agents. Install it into
**your** agent project via an adapter:

> `mutiny init` → connect adapter → `mutiny run` → search for policy breaks → prove on traces → minimize → save permanent regression tests.

**Shipped today:** Adapter #1 — **OpenAI Agents SDK**. Install with
`pip install mutiny-ai` (CLI stays `mutiny`; see root README /
[PUBLISHING.md](./PUBLISHING.md)). Sample/demo agents are **reference harnesses**,
not the primary product.

**Safety:** Authorized testing only. Targets are local / in-process / localhost
with sandboxed mock tools for demos.

---

## Start here

| If you want… | Read |
|---|---|
| Install + try in 5 minutes | [Root README](../README.md) |
| CLI flags (`init` / `run` / `test`) | [CLI.md](./CLI.md) |
| Replay regressions in GitHub Actions CI | [CI.md](./CI.md) |
| Write or read `policy.yaml` | [POLICY_CHEATSHEET.md](./POLICY_CHEATSHEET.md) · [starter packs](../examples/policy_packs/) |
| Packaging / PyPI | [PUBLISHING.md](./PUBLISHING.md) |
| Clean-machine bootstrap | [COLD_START.md](./COLD_START.md) |
| Hosted rate-limit tuning and 429 responses | [RATE_LIMITS.md](./RATE_LIMITS.md) |
| Contribute / first PR | [CONTRIBUTING.md](../CONTRIBUTING.md) · [GOOD_FIRST_ISSUES.md](./GOOD_FIRST_ISSUES.md) |
| Architecture boundaries | [ARCHITECTURE.md](./ARCHITECTURE.md) |
| How the system runs | [SYSTEM_DESIGN.md](./SYSTEM_DESIGN.md) |
| What's next / readiness | [ROADMAP.md](./ROADMAP.md) · [PRODUCTION_READINESS.md](./PRODUCTION_READINESS.md) |
| Why we chose X | [DECISION_LOG.md](./DECISION_LOG.md) (esp. ADR-017, ADR-018) |
| Support / Windows / security | [SUPPORT.md](../SUPPORT.md) · [SECURITY.md](../SECURITY.md) |
| Governance / who maintains what | [GOVERNANCE.md](../GOVERNANCE.md) · [MAINTAINERS.md](../MAINTAINERS.md) |
| Citing Mutiny | [CITATION.cff](../CITATION.cff) |

---

## Document map

| Document | Owns | Does not own |
|---|---|---|
| [PRD.md](./PRD.md) | Product intent, users, requirements, non-goals | Algorithms, package layout, day-by-day tasks |
| [ARCHITECTURE.md](./ARCHITECTURE.md) | Principles, layering, package ownership, constraints | Product roadmap, competitor detail |
| [HOSTED_INGESTION.md](./HOSTED_INGESTION.md) | CLI → Hosted ingest contract + API + CLI sync + Web observe + exec removal (M-PR8A–E) | Optional `mutiny test --hosted` / `mutiny sync` |
| [SYSTEM_DESIGN.md](./SYSTEM_DESIGN.md) | Lifecycles, data contracts, flows, diagrams | Milestone scheduling, demo narration |
| [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md) | Milestones, DoD, sequencing | Product vision, long-term roadmap |
| [DEMO_SCRIPT.md](./DEMO_SCRIPT.md) | Live demo scripts, backup, Q&A | System internals |
| [COLD_START.md](./COLD_START.md) | Clean-machine bootstrap + smoke gate | Product narrative |
| [API_HEALTH.md](./API_HEALTH.md) | Hosted health response fields and interpretation | External model connectivity or customer adapter validation |
| [RATE_LIMITS.md](./RATE_LIMITS.md) | Hosted limiter defaults, identities, and Retry-After behavior | Distributed quotas or client retry implementations |
| [GOOD_FIRST_ISSUES.md](./GOOD_FIRST_ISSUES.md) | Catalog of small contributor tasks | Execution ownership of Core redesigns |
| [CLI.md](./CLI.md) | `mutiny` commands and flags from `--help` | Hosted UI walkthrough |
| [CI.md](./CI.md) | Reusable GitHub Actions workflow for `mutiny test`, inputs/outputs, report uploads | Hosted ingest or campaign scheduling |
| [POLICY_CHEATSHEET.md](./POLICY_CHEATSHEET.md) | Supported `policy.yaml` rule kinds, operators, and tiny examples | Evaluator redesign or new operators |
| [../examples/policy_packs/](../examples/policy_packs/) | Curated starter `policy.yaml` packs (FinTech, DevOps, Support/PII, Healthcare) | Live tool integrations or compliance certification |
| [../CHANGELOG.md](../CHANGELOG.md) | Unreleased + release notes | Live demo narration |
| [DEVPOST.md](./DEVPOST.md) | Short public pitch copy | Live demo choreography |
| [COMPETITOR_ANALYSIS.md](./COMPETITOR_ANALYSIS.md) | Competitive landscape (claims freeze) | Mutiny feature specs |
| [DECISION_LOG.md](./DECISION_LOG.md) | Architecture Decision Records | Ongoing task lists |
| [ROADMAP.md](./ROADMAP.md) | Phased future work | Near-term execution detail |
| [PRODUCTION_READINESS.md](./PRODUCTION_READINESS.md) | Ship/no-ship readiness; Local vs Hosted gates | Day-to-day feature scheduling |
| [DESIGN.md](./DESIGN.md) | Pointer to Hosted visual canon | Product requirements |

Community files at repo root: [CONTRIBUTING](../CONTRIBUTING.md),
[CODE_OF_CONDUCT](../CODE_OF_CONDUCT.md), [SECURITY](../SECURITY.md),
[SUPPORT](../SUPPORT.md), [LICENSE](../LICENSE).

---

## Conflict resolution

1. **Product intent** → PRD  
2. **Hard engineering constraints / boundaries** → ARCHITECTURE  
3. **Behavioral contracts (how the system works)** → SYSTEM_DESIGN  
4. **What to build next / DoD** → IMPLEMENTATION_PLAN  
5. **Why we chose X** → DECISION_LOG  

**Supporting:** ROADMAP (phased future), PRODUCTION_READINESS (Local vs Hosted ship/no-ship gates), HOSTED_INGESTION (ingest contract).

If docs disagree, fix the docs in that order—do not silently pick a convenient interpretation in code.

**Install claims:** Prefer the root README. Primary path is `pip install mutiny-ai` (CLI stays `mutiny`). Never recommend bare `pip install mutiny` / `mutiny-sdk` (those names are taken by other projects). Git/source install is optional — see [PUBLISHING.md](./PUBLISHING.md).

---

## Reading order (new engineer)

1. Root [README](../README.md) (What / Why / Install / Try)  
2. [PRD.md](./PRD.md) (thesis + non-goals)  
3. [ARCHITECTURE.md](./ARCHITECTURE.md) (boundaries)  
4. [SYSTEM_DESIGN.md](./SYSTEM_DESIGN.md) (how it runs)  
5. [DECISION_LOG.md](./DECISION_LOG.md) (ADR-017 customer-project primary; ADR-018 adapter-first)  
6. [ROADMAP.md](./ROADMAP.md) / [GOOD_FIRST_ISSUES.md](./GOOD_FIRST_ISSUES.md) as needed  

---

## Product shape (canonical)

```
Customer agent project
        ↑
OpenAI Agents SDK Adapter   ← Adapter #1 (shipped)
        ↑
   Adapter Layer            ← future: LangGraph, CrewAI, PydanticAI, AutoGen, HTTP, …
        ↑
   Mutiny Core              ← behavioral fuzz-testing engine
        ↑
   CLI (mutiny init / run / test)  ← primary
   Hosted API + UI                 ← secondary
   Sample / demo agent             ← reference harness
```

Screenshots / demo assets: [`docs/assets/`](./assets/) — live Hosted PNGs + optional GIF; SVG storyboard remains as a static diagram. See [`assets/README.md`](./assets/README.md). Release notes: [`CHANGELOG.md`](../CHANGELOG.md).
