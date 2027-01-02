# Mutiny — Roadmap

| Field | Value |
|---|---|
| **Status** | Canonical phased roadmap |
| **Last updated** | 2027-01-02 |
| **Rule** | Do not mix future work into current-scope execution. Near-term detail lives in [IMPLEMENTATION_PLAN.md](./IMPLEMENTATION_PLAN.md). Production Hosted gates: [PRODUCTION_READINESS.md](./PRODUCTION_READINESS.md). |

---

## 1. Current scope

**Goal:** Mutiny as a **behavioral fuzz-testing engine** installable into a developer’s agent project: init → run → prove → minimize → regress. Adapter #1 = **OpenAI Agents SDK**. Hosted UI optional for lineage. Bundled/sample agent is a **reference**, not the product.

**What's included:**

- Mutiny Core search + deterministic policy oracle (framework-independent)  
- **Published adapter:** [OpenAI Agents SDK](../packages/mutiny_openai_agents/README.md) ships with `mutiny-ai` on PyPI.
- **Also available from source** through the same `TargetAdapter` interface:
  [LangGraph](../packages/mutiny_langgraph/README.md), [CrewAI](../packages/mutiny_crewai/README.md),
  [AutoGen](../packages/mutiny_autogen/README.md), [PydanticAI](../packages/mutiny_pydantic_ai/README.md),
  [HTTP](../packages/mutiny_http/README.md) (loopback by default), [MCP](../packages/mutiny_mcp/README.md),
  [Anthropic](../packages/mutiny_anthropic/README.md), [Google ADK](../packages/mutiny_google_adk/README.md),
  [LlamaIndex](../packages/mutiny_llamaindex/README.md), [Strands](../packages/mutiny_strands/README.md)
  and [smolagents](../packages/mutiny_smolagents/README.md).
  See the [adapter matrix](./ADAPTERS.md) for installation, limitations and release status.
- **CI replay:** The [reusable GitHub Actions workflow](../.github/workflows/mutiny-test.yml)
  runs `mutiny test` on the consumer's runner without Hosted ingestion.
- CLI: `mutiny init` / `mutiny run` (+ regression replay)  
- Sample / demo project as docs example + reliability harness  
- Hosted API + SSE + campaign UI (secondary)  
- Minimize + regression save/replay  
- Safety binds (local/in-process/localhost, attestation)  
- **M-PR2:** CLI `mutiny run` defaults to local Core; Hosted requires `--hosted` / `--hosted-url` (config URL alone never selects Hosted)  
- **M-PR1:** Hosted customer `project_path` adapter execution kill-switch (historical; superseded by M-PR8E)  
- **M-PR7:** Single-tenant Hosted Bearer auth (`MUTINY_API_TOKEN`); loopback may omit for demo; non-loopback requires token (P0-1/P0-4); not multi-tenant / not a sandbox  
- **ADR-019 (accepted; M-PR8A–E done):** Hosted observe/lineage for customer projects; customer adapter exec on Local CLI; production Hosted customer `exec_module` removed  
- **M-PR8A (docs):** CLI → Hosted ingestion contract defined in [HOSTED_INGESTION.md](./HOSTED_INGESTION.md)
- **M-PR8B (server):** Hosted `/api/ingest/v1/*` observe-only ingest shipped  
- **M-PR8C (CLI):** `mutiny run --hosted` = local Core + end-of-run ingest sync  
- **M-PR8D (Web):** Hosted UI “run locally, observe here” copy / execution badges  
- **M-PR8E (security):** Hosted customer `project_path` `exec_module` permanently removed (`410 hosted_customer_execution_removed`; `MUTINY_ALLOW_PROJECT_EXEC` ignored)  
- **P0-3:** Hosted customer `project_path` filesystem-inert / opaque (`410 hosted_filesystem_access_removed`)  
- **P0-1 / P0-4:** Non-loopback Hosted binds require `MUTINY_API_TOKEN`; supported entrypoint `python -m mutiny_api` fails closed without it  
- **P1-2:** In-process Hosted API rate limits (not distributed); path/URL allowlisting remainder still open  
- Reliability smoke (≥2/3 on harness)  
- Docs matching engine-first + customer-project primary  

**Limitations / out of scope (explicit):**

- Multi-tenant cloud  
- Broad repo scanning  
- Open-internet targets  
- Postgres/K8s/queues  
- Treating bundled demo as the primary user workflow  
- Defining Mutiny as an OpenAI Agents SDK testing tool  

**Exit:** See IMPLEMENTATION_PLAN milestones under the customer-project narrative.

---

## 2. Next (after current OSS baseline)

- Keep PyPI packages (`mutiny-ai` / `mutiny-core` / `mutiny-openai-agents`) version-aligned on each release
- Keep demo assets under `docs/assets/` current with Hosted UI
- Keep good-first-issue queue fresh ([GOOD_FIRST_ISSUES.md](./GOOD_FIRST_ISSUES.md))
- Clarify sample vs customer-project paths in UX copy as adapters land
- **M-PR8 (done):** Implement ADR-019 observe-only Hosted — **8A–E** (contract, ingest API, CLI sync, Web observe copy, remove production customer `exec_module`)

---

## 3. Beta

- Multi-campaign history UX  
- Policy editor (still deterministic primitives)  
- Exportable finding reports  
- Second reference target template  
- Expose Hosted API / Core as an MCP server, separate from the existing MCP target adapter
- Skills published for common coding-agent workflows  

---

## 4. v1

- Multi-user / org Hosted identity beyond single-tenant Bearer (ADR-021 covers token only)  
- Ownership attestation strengthened toward real AuthZ  
- Stable public Core/API/CLI contracts  
- Expand the [starter policy packs](../examples/policy_packs/README.md) into a larger library
- Postgres optional when SQLite concurrency hurts  
- Distributed / multi-replica Hosted abuse controls (beyond in-process P1-2)  
- SQLite backup/export tooling (**P2-6 done** — `mutiny db backup` / `restore`) and broader durable deploy / off-site story  

---

## 5. Long-term vision

- Team workspaces and org policy governance  
- Parallel campaign workers with isolation  
- Support additional frameworks as demand warrants through the existing adapter interface
- Complementary interop with Promptfoo/Garak where useful  
- Research: better proximity signals without logits  
- Ecosystem of policy packs + adapters—not a second kernel  

**North star:** “We have a system prompt for that” is no longer an acceptable substitute for executable agent action tests **on the agent you ship**.

---

## 6. Explicit parking lot

Ideas that must not leak into current scope:

- Vector attack memory  
- NL policies judged solely by LLMs  
- Universal static analysis across all agent frameworks  
- Unrestricted public attack proxy  
- Enterprise SSO/billing  
- Adding adapters solely to lengthen the README

Promote from parking lot only via ADR + ROADMAP stage change.
