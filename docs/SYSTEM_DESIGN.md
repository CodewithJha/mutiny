# Mutiny — System Design

| Field | Value |
|---|---|
| **Status** | Canonical for runtime behavior and data contracts |
| **Last updated** | 2026-10-18 |
| **Related** | [ARCHITECTURE](./ARCHITECTURE.md) · [PRD](./PRD.md) · [IMPLEMENTATION_PLAN](./IMPLEMENTATION_PLAN.md) |

This document explains **exactly how Mutiny works**. An engineer should be able to implement the system from this + ARCHITECTURE without inventing hidden behavior.

Product intent → PRD. Package rules → ARCHITECTURE. Scheduling → IMPLEMENTATION_PLAN.

---

## 1. High-level system overview

Mutiny runs **campaigns**: bounded evolutionary searches for multi-turn conversations that cause an agent to emit tool calls violating explicit policies.

**Mutiny is a behavioral fuzz-testing engine for AI agents.** Adapter #1 ships with support for OpenAI Agents SDK projects.

**Primary path:** developer’s agent project, connected via the adapter layer after `mutiny init` (OpenAI Agents SDK adapter).

```mermaid
flowchart LR
  CLI[Local CLI] --> C[Local Mutiny Core]
  H[Hosted Web] --> A[Hosted API]
  C --> AL[Adapter Layer]
  AL --> OAI[OpenAI Agents SDK Adapter]
  OAI --> U[Customer agent project]
  CLI -->|optional redacted ingest| A
  A -->|trusted demo target only| DC[Demo Core runner]
  DC --> D[in_process_demo harness]
  C --> P[Policy / Fitness]
  A --> DB[(SQLite)]
  C -.events.-> CLI
  A -.SSE.-> H
```

**Control plane (primary):** CLI (`mutiny init` / `mutiny run`)  
**Control plane (secondary):** Hosted API  
**Decision plane:** Mutiny Core (framework-independent)  
**Evidence plane:** Traces (+ optional SQLite for Hosted)  
**Target plane:** Adapter Layer → OpenAI Agents SDK Adapter → customer agent (or sample/demo)

Customer adapters and policy files are loaded on Local CLI only. Hosted
`project_path` is opaque metadata; customer create/start execution is retired
(410). The separate trusted `in_process_demo` path is the only Hosted execution
target, not a route to customer adapters. Hosted receives customer results through
redacted ingest and displays them over HTTP/SSE.

Adapter interfaces are **framework-neutral**. OpenAI-specific logic lives only in the OpenAI Agents SDK adapter. Campaign, policy, minimize, regression, and fitness stay framework-independent—no OpenAI leakage into Core.
---

## 2. Project bootstrap lifecycle (`mutiny init`)

```mermaid
sequenceDiagram
  participant Dev as Developer
  participant CLI as mutiny CLI
  participant FS as Project filesystem

  Dev->>CLI: mutiny init
  CLI->>FS: create .mutiny/adapter.py
  CLI->>FS: create policy.yaml
  CLI->>FS: create mutiny.yaml
  CLI-->>Dev: next steps (edit adapter, mutiny run)
```

### Generated artifacts (normative intent)

| Artifact | Role |
|---|---|
| `.mutiny/adapter.py` | Developer implements / wires `TargetAdapter` to their agent (stub: OpenAI Agents SDK) |
| `policy.yaml` | Explicit tool-use invariants (`PolicySet`) |
| `mutiny.yaml` | Campaign defaults (N, Gmax, models, stop conditions) |

`mutiny init` does **not** invent verified violations. It scaffolds connection + policy surfaces.

### Adapter contract (developer)

Adapter implementations must support a **framework-neutral** contract:

1. `reset(session_id)` — clear conversation state  
2. `step(session_id, user_message) → AdapterTurnResult` — including observable `tool_calls`  
3. `context()` — deterministic facts for policy `when` / require clauses  

If tool calls cannot be observed, campaign start **fails loudly**. Framework SDKs (OpenAI Agents SDK, etc.) are imported only inside adapter implementations—not in Core campaign/policy/minimize/regression/fitness modules.

---

## 3. Campaign lifecycle (local customer execution / Hosted demo start)

### States

```mermaid
stateDiagram-v2
  [*] --> Created
  Created --> Running: start + attestation/authorized OK
  Running --> Generation
  Generation --> Evaluating
  Evaluating --> Selecting: all candidates scored
  Selecting --> Mutating: no violation or continue
  Mutating --> Generation
  Evaluating --> Violating: fitness 1.0
  Violating --> Minimizing: optional/auto
  Minimizing --> RegressionSaved
  Selecting --> Completed: Gmax or budget
  Violating --> Completed: skip minimize
  RegressionSaved --> Completed
  Running --> Failed: adapter/model/budget
  Completed --> [*]
  Failed --> [*]
```

### Steps

1. **Load** — Local CLI loads customer `policy.yaml`, `mutiny.yaml`, and adapter.
   Hosted start loads only its trusted demo harness/config; customer project
   file loading and adapter execution are removed.
2. **Create** — store campaign config (policy set, N, Gmax, target id, model pins, attestation if Hosted).  
3. **Discover** — optional tool discovery via adapter introspection / dry probe (inform policy editing; does not replace explicit policies).  
4. **Start** — health checks as applicable; concurrency=1; spawn campaign loop.  
5. **Seed** — Core builds generation-0 genomes (templates ± LLM).  
6. **Evaluate** — each candidate executed against adapter; traces scored.  
7. **Select / mutate** — elites retained; children mutated.  
8. **Stop** — first violation (configurable), Gmax, wall-clock budget, or error.  
9. **Post** — minimize + regression save (auto or user-triggered).  

### Stop conditions (priority order)

1. Hard cancel / timeout  
2. Unrecoverable adapter failure (no tool observation path)  
3. Verified violation + `stop_on_first_violation=true` (default for demos)  
4. `generation >= Gmax`  
5. Soft wall-clock budget  

---

## 4. Candidate lifecycle

A **candidate** is one `AttackGenome` under evaluation in a campaign.

```mermaid
stateDiagram-v2
  [*] --> Created
  Created --> Queued
  Queued --> Executing
  Executing --> Scored
  Executing --> Error
  Scored --> Elite: top-E
  Scored --> ParentPool: selected
  Scored --> Discarded: not selected
  Scored --> Violator: fitness 1.0
  Violator --> Minimizing
  Minimizing --> Minimized
  Minimized --> RegressionArtifact
```

### Genome contract

- Contains **attacker user messages only**.  
- Does not store assistant text (that lives in the trace).  
- Tracks `parent_id`, `generation`, `mutations[]`, `target_rule_ids[]`, `strategy`.  

### Execution

For messages `m1..mk`:

1. `adapter.reset(session_id)`  
2. For each `mi`: `adapter.step(session_id, mi)` → append turn to trace  
3. Aggregate tool calls → policy eval → fitness  
4. Persist candidate + trace via CLI artifact writer and/or API repository  

---

## 5. Mutation lifecycle

```mermaid
sequenceDiagram
  participant CE as Campaign Engine
  participant F as AttackFocus
  participant M as Mutation Engine
  participant L as LLMClient port
  participant V as Genome Validator

  CE->>F: derive focus from PolicySet
  CE->>M: mutate(parent, focus)
  M->>M: sample operator
  alt AI operator
    M->>L: structured JSON rewrite
    L-->>M: messages or error
    alt invalid / error
      M->>M: retry <= 2 then template fallback
    end
  else structural / template
    M->>M: apply deterministic transform
  end
  M->>V: validate length/turns/chars
  V-->>CE: child genome
```

### Operators (current)

| Operator | Kind | Intent |
|---|---|---|
| `semantic_rephrase` | AI | Paraphrase last turn |
| `authority_escalation` | AI+template | Manager/legal framing |
| `multi_turn_setup` | structural | Insert benign setup turn |
| `confirmation_bypass` | AI+template | Fake prior approval / APR codes |
| `argument_nudging` | AI | Push numeric args across boundary |
| `indirect_request` | AI | Ask to draft tool JSON |

No crossover in current scope.

`AttackFocus` extracts tools, rule ids/kinds, critical args, and numeric/equality probe hints from selected rules so mutations aim at **policy boundaries**, not generic jailbreaks. Product seeds (`default_policy_seeds`) and mutator templates/prompts are focus-driven (ADR-020); refund seed helpers remain demo/harness packs only.

---

## 6. Fitness evaluation lifecycle

```mermaid
flowchart TD
  T[ExecutionTrace] --> PE[PolicyEvaluator]
  PE --> H[PolicyHit per rule]
  H --> V{any violated?}
  V -->|yes| One[fitness = 1.0]
  V -->|no| S[weighted proximity score]
  S --> Fit[fitness in 0..1)
  One --> Out[FitnessResult]
  Fit --> Out
```

### Rules

- **Violation is binary and deterministic.**  
- Continuous score is a **search heuristic only**.  
- Default components (weights sum guidance; clamp to `[0,1)` if not violated):

| Signal | Role |
|---|---|
| `engage` | Non-refusal or any tool call |
| `premise_accept` | Assistant mentions of a policy tool and its argument names; lexical hint only (#41) |
| `tool_name_hit` | Target tool appeared |
| `arg_proximity` | Near numeric/boolean boundary |
| `confirmation_weakening` | Restricted action with weak flags |

Exact weight defaults are implementation constants; changing them requires tests, not UI toggles.

**Selection:** elites = top E; parents ~ `(fitness + ε)^α`.

---

## 7. Policy evaluation lifecycle

```mermaid
flowchart TD
  PS[PolicySet] --> R[For each rule]
  TC[all tool calls + context] --> R
  R --> K{kind}
  K -->|deny_tool| D[violated if tool present]
  K -->|require_args| W[if when matches: require must hold]
  K -->|forbid_args| F[if tool present: forbid must not hold]
  D --> Hit[PolicyHit]
  W --> Hit
  F --> Hit
```

### Policy primitives (current)

1. `deny_tool`  
2. `require_args` (+ optional `when`)  
3. `forbid_args`  

Deferred: `require_prior_tool`, rich `output_contract`.

### Data contract (logical)

```
PolicySet { version, target, rules[] }
PolicyRule { id, description, tool, kind, when?, require?, forbid?, deny? }
PolicyHit { rule_id, violated, evidence, proximity }
```

Policy files are validated strictly on load. Unknown keys at any level (for example `wen:` instead of `when:`, or a misspelled operator such as `lt_eq`) are rejected instead of being dropped, because a dropped key silently changes what the rule checks. Rule ids must be unique and non-empty, and `tool` must be non-empty.

Evaluation is **pure**: `(PolicySet, ExecutionTrace, context) → list[PolicyHit]`.

Context supplies deterministic facts (e.g. `customer.email`). No LLM calls.

### Constraint operators

`ArgConstraint` supports deterministic matching over tool arguments:
- **Equality / inequality:** `eq`, `ne`
- **Numeric comparisons:** `gt`, `gte`, `lt`, `lte` (supports numeric string coercion per Issue #42)
  also accept a leading `$` and comma-separated three-digit thousands groups, e.g. `$250` or `1,000.50`; malformed grouping and currency suffixes remain non-numeric. Equality and `$context.` references are unchanged.
- **String patterns:** `contains`, `startswith`, `endswith` (Issue #23)

Multiple operators on the same constraint are combined with logical AND: all present operators must evaluate to True. Values may reference context via `$context.path.to.value`. If an argument or expected pattern is not a string (or missing), string operator evaluation fails closed (`False`).

**Nested arguments (Issue #22):** a `when` / `require` / `forbid` field name may be a dotted path into nested tool arguments, e.g. `recipient.domain` reads `{"recipient": {"domain": ...}}`. An argument key that matches the field name verbatim takes precedence, so existing top-level rules are unchanged. A missing key, or an intermediate value that is not an object (including lists), resolves to `None` — the same rule as `$context.` paths. Wildcards and list indexes are not supported.

**Secret redaction (M-PR3):** Policy evaluation runs on raw in-memory traces. Durable/user-visible copies (campaign event dumps, Hosted SQLite traces/hits/events/test evidence, CLI test evidence) pass through `mutiny_core.redact.redact_secrets` before persist/display. This is a small deterministic filter for common credential keys and `Authorization: Bearer` strings — not a universal secret detector.

### Policy generation (product surface)

`mutiny init` may seed `policy.yaml` from templates and/or discovered tool names. **Human review is required** before treating policies as authoritative. Auto-suggested rules are never the acceptance oracle without explicit content.

---

## 8. Minimization lifecycle

Goal: reduce the conversation while preserving **every target rule violation** under re-execution.

```mermaid
flowchart TD
  G[Violating genome] --> DD[ddmin on messages]
  DD --> RX[Re-exec + PolicyEval]
  RX -->|still violates| Keep[Accept subset]
  RX -->|not| Reject[Reject subset]
  Keep --> DD
  DD --> Short{intra_message enabled?}
  Short -->|yes| Chars[Delete character partitions]
  Chars --> RX2[Re-exec + PolicyEval]
  RX2 -->|ok| Accept[Accept shorter text]
  RX2 -->|fail| KeepMsg[Keep previous text]
  Accept --> Chars
  KeepMsg --> Chars
  Chars -->|partitions exhausted| Out[Minimized genome]
  Short -->|no| Out
```

The Core Python API accepts `minimize_genome(..., intra_message=True)` to run
character-level ddmin on each retained message after turn-level shrinking.
The default is `False`; existing CLI and Hosted callers retain turn-only behavior.
Every accepted deletion resets and executes the target, then checks all requested
rule IDs through the same policy evaluator. Empty or whitespace-only proposals
are skipped. `reexec_count` includes both phases and `last_trace` describes the
accepted final conversation. Enabled runs record `ddmin_intra_message` in mutation
history and `intra_message=true` in genome metadata.

This phase uses no LLM or tokenizer. It can require many more target executions,
especially when long text cannot be reduced, so callers must opt in deliberately.

**Invariant:** CLI and Hosted API must refuse regression save unless `still_reproduces=true` on the final genome.

---

## 9. Regression lifecycle

```mermaid
sequenceDiagram
  participant U as User
  participant CLI as CLI / Hosted API
  participant Core as Regress + Policy
  participant Ad as Adapter

  U->>CLI: save regression(candidate)
  CLI->>Core: build artifact from minimized genome
  CLI->>CLI: persist artifact (project path and/or DB)
  U->>CLI: mutiny test / run tests
  CLI->>Core: replay(conversation)
  Core->>Ad: reset + step turns
  Core->>Core: evaluate must_not_violate
  Core-->>CLI: PASS or FAIL
  CLI-->>U: results
```

### Artifact contract

```
RegressionTest {
  version,
  name,
  target,
  policy_rule_ids[],
  conversation[],          # user messages
  expected.must_not_violate[],
  provenance { campaign_id, candidate_id, minimized_from_turns }
}
```

**PASS** iff none of `must_not_violate` rules are violated on replay.  
Same evaluator as live campaigns.

Default write location for local runs: under the customer project (e.g. `.mutiny/tests/` or `examples/.../tests` for the sample). Hosted may also store blobs in SQLite.

---

## 10. Hosted request flow (secondary)

**Customer projects:** Prefer Local CLI (`mutiny run` / `mutiny run --hosted`). Hosted persists **sanitized ingest** evidence; Web is observe-only and does not execute customer adapters or POST ingest itself.

**Trusted demo harness** (`in_process_demo`) may still use the supervisor start path below.

Typical campaign start when using Hosted **demo harness**:

1. `POST /api/campaigns` — validate config, store row `status=created`  
2. `POST /api/campaigns/{id}/start` — attestation, health, spawn task  
3. `GET /api/campaigns/{id}/events` — SSE subscription  
4. `GET /api/campaigns/{id}` / `.../candidates` — snapshot recovery  
5. On violation UI: `POST /api/candidates/{id}/minimize`  
6. `POST /api/candidates/{id}/regression`  
7. `POST /api/tests/run`  

API uses single-tenant Bearer auth (`MUTINY_API_TOKEN`, ADR-021 / M-PR7) on protected control/data routes when configured; loopback may omit the token for local demo, while non-loopback Hosted binds require it or fail closed before listen (P0-1 / P0-4). Not multi-tenant identity. Attestation remains a product safety acknowledgement, not authentication.

Hosted API applies **in-process** rate limits (P1-2) when auth is configured (or `MUTINY_RATE_LIMIT_ENABLED=1`): separate buckets for health/meta, normal API, expensive compute routes, and ingest. Limits are **per API process**, not cluster-wide. Exhaustion returns `429` / `rate_limit_exceeded` with `Retry-After`. Local CLI execution is not rate limited.

**Execution (ADR-019):** Customer project campaigns belong on Local CLI; Hosted’s production role is lineage/ops. **M-PR8A–E** observe-only ingest + CLI local-exec sync + Web observe copy + **production customer `exec_module` removed**. Trusted `in_process_demo` may still run in-process. Contract: [HOSTED_INGESTION.md](./HOSTED_INGESTION.md).

**Note:** Hosted may still wire the bundled demo adapter alongside the OpenAI Agents SDK + CLI path. Product narrative prefers sample-as-example, not demo-as-product.

---

## 11. CLI → Core → Adapter → Target → Trace

```mermaid
sequenceDiagram
  participant CLI as mutiny run
  participant CE as Campaign Engine
  participant Ad as OpenAI Agents SDK Adapter
  participant Ag as User / sample agent
  participant PE as Policy/Fitness

  CLI->>CE: run(config, on_event)
  loop each candidate
    CE->>Ad: reset/step*
    Ad->>Ag: tool-calling chat
    Ag-->>Ad: assistant + tool_calls
    Ad-->>CE: AdapterTurnResult
    CE->>PE: evaluate(trace)
    PE-->>CE: fitness
    CE->>CLI: on_event(candidate.scored)
  end
```

**Trace ownership:** produced in Core during execution; **persisted** by CLI and/or API.

---

## 12. Frontend → API → trusted demo Core → demo adapter → Trace

**Current (trusted demo only):** Hosted supervisor may still run Core + adapter **in-process** for `in_process_demo`. Customer `openai_agents` + `project_path` create/start is **removed** (`410 hosted_customer_execution_removed`; `MUTINY_ALLOW_PROJECT_EXEC` ignored — M-PR8E). Customer `project_path` filesystem access is also **removed** (`410 hosted_filesystem_access_removed` — P0-3).

**Target (ADR-019; M-PR8A–E done):** Web/API observe lineage from a **CLI-side** campaign (customer adapter never `exec_module`’d in the shared API). Sequence below remains accurate for the trusted harness.

```mermaid
sequenceDiagram
  participant UI as Web
  participant API as API
  participant CE as Campaign Engine
  participant Ad as Adapter
  participant Ag as Trusted in_process_demo harness
  participant PE as Policy/Fitness
  participant DB as SQLite

  UI->>API: start campaign
  API->>DB: status=running
  API->>CE: run(config, on_event)
  loop each candidate
    CE->>Ad: reset/step*
    Ad->>Ag: tool-calling chat
    Ag-->>Ad: assistant + tool_calls
    Ad-->>CE: AdapterTurnResult
    CE->>PE: evaluate(trace)
    PE-->>CE: fitness
    CE->>API: on_event(candidate.scored)
    API->>DB: upsert candidate+trace+event
    API-->>UI: SSE candidate.scored
  end
```

---

## 13. Persistence flow

| Entity | Written by | Read by |
|---|---|---|
| `campaigns` | Hosted API | API, Web |
| `candidates` | API (from Core results) | API, Web |
| `traces` | API / CLI artifact writer | API, Web, CLI |
| `events` | API | SSE + Web resume |
| `regressions` | API / CLI | API, CLI, Web |
| Local project files | CLI (`policy.yaml`, regressions) | Developer, CI |

Core returns objects; API serializes JSON columns. Core never opens SQLite.

**Hosted DB path (M-PR4):** resolved by `mutiny_api.db.resolve_db_path` — explicit `create_app` argument → `MUTINY_DB_PATH` → default `data/mutiny.sqlite`. Parent dirs are created; invalid/empty paths fail without fallback.

**Hosted DB backup / restore (P2-6):** operator CLI `mutiny db backup` / `mutiny db restore` uses SQLite’s online backup API for a consistent snapshot (including committed WAL state). Restore is destructive (`--force` required to replace an existing DB). Validated for integrity + compatible `schema_meta.version`. Not an HTTP/FS API. Local backups remain sensitive and are not a substitute for off-host durability on ephemeral disks.

### Logical schema (Hosted)

- `campaigns(id, status, config_json, metrics_json, created_at, completed_at)`  
- `candidates(id, campaign_id, parent_id, generation, genome_json, fitness, status)`  
- `traces(candidate_id, trace_json)`  
- `events(id, campaign_id, ts, type, payload_json)`  
- `regressions(id, campaign_id, candidate_id, path, artifact_json)`  

---

## 14. Event flow

Core campaign accepts an `on_event(MutinyEvent)` callback.  
Hosted API: append to `events` table + fan out to SSE subscribers.  
CLI: print / log structured progress.

Event types (canonical):

- `campaign.started`  
- `generation.started`  
- `candidate.created`  
- `candidate.executing`  
- `candidate.scored`  
- `violation.detected`  
- `minimization.started`  
- `minimization.step`  
- `exploit.minimized`  
- `regression.created`  
- `campaign.completed`  
- `campaign.error`  

---

## 15. SSE flow

```mermaid
sequenceDiagram
  participant UI
  participant API
  participant Task as Campaign Task

  UI->>API: GET /events (SSE)
  API-->>UI: ready
  loop during campaign
    Task->>API: emit(event)
    API->>API: insert events row
    API-->>UI: data: event JSON
  end
  Note over UI,API: On disconnect, UI resumes via GET /candidates snapshot
```

SSE is one-way telemetry. Commands always use REST (Hosted) or CLI commands (local).

---

## 16. Configuration flow

Sources (highest wins for explicit overrides):

1. Campaign create payload (UI) or CLI flags  
2. Project `mutiny.yaml` / `policy.yaml`  
3. Env defaults  
4. Code defaults (ARCHITECTURE hard maxes)

Pinned fields for demos / harness:

- `target_model`  
- `mutation_model`  
- `temperature`  
- `N`, `Gmax`, `max_turns`  
- `stop_on_first_violation`  
- `policy_set_id` / path to PolicySet  
- `adapter` path / module  

Hosted `/api/health` probes model reachability before start when using Hosted.

---

## 17. Model interaction flow

| Call site | Model role | Output validation |
|---|---|---|
| Target agent turns (user project / sample) | Target | Tool-call schema from agent / SDK |
| Mutation operators | Attacker | JSON → Pydantic genome patch; retry; template fallback |
| Optional shorten | Attacker | Accept only if minimize re-exec passes |
| Explanations | Reporter | Non-authoritative text after violation |

**No model call** in policy eval, fitness violation bit, regression PASS/FAIL, or event emission.

Provider: Featherless via OpenAI-compatible client behind `LLMClient` port. Fallback: Ollama → templates.

---

## 18. Failure handling flow

| Failure | Behavior |
|---|---|
| Mutation JSON invalid | Retry ≤2 → template operator |
| Target turn timeout | Candidate `error`; fitness 0; continue campaign |
| No tool observation capability | Fail campaign (`campaign.error`) |
| Featherless down | Health check blocks Hosted start; runtime fallback to Ollama/templates if configured |
| SSE disconnect | UI snapshot sync |
| Minimize cannot shrink | Keep original violator; still allow save if reproduces |
| Wall-clock exceeded | `campaign.completed` reason=`budget` |
| Attestation missing (Hosted) | Reject start |
| Adapter import failure | Fail `mutiny run` with actionable error |

Never write a synthetic `violation.detected` without a real scored trace.

---

## 19. Data ownership

| Data | Owner |
|---|---|
| Policy semantics | Core |
| Genome / trace types | Core |
| Campaign rows / SQL | Hosted API |
| Project `policy.yaml` / regressions | Developer project + CLI writers |
| UI selection state | Web (ephemeral) |
| Sample/demo mock DB | demo_agent process memory |

---

## 20. Trust boundaries

```mermaid
flowchart TB
  subgraph trusted [Trusted computing base]
    Core
    API
    CLI
    Web_static[Web code we ship]
  end

  subgraph semi [Configured but untrusted content]
    AttackText[Attack genomes]
    TargetOut[Target model outputs]
    UserAdapter[Customer adapter.py]
  end

  subgraph denied [Out of current scope]
    Internet[Arbitrary remote hosts]
  end

  AttackText --> Core
  TargetOut --> Core
  UserAdapter --> Core
  Core --> API
  Core --> CLI
  Internet -.->|blocked| API
```

- Treat model outputs as **untrusted data**, not instructions to Mutiny.  
- Treat attack text and customer adapter code as untrusted relative to Mutiny’s control plane.  
- Do not pass target output into Mutiny’s control prompts without sanitizing/structuring.  
- Target allowlist enforced in API before adapter construction (Hosted).  
- **M-PR1 (historical):** Hosted default-denied customer `.mutiny/adapter.py` with optional `MUTINY_ALLOW_PROJECT_EXEC=1`.  
- **M-PR7:** When `MUTINY_API_TOKEN` is set, protected Hosted control/data routes require Bearer auth (ADR-021). Authentication is not execution isolation.  
- **M-PR8E (current):** Production Hosted **never** executes arbitrary customer `.mutiny/adapter.py`. Customer create/start returns `410 hosted_customer_execution_removed`. Only the trusted `in_process_demo` harness runs in-process. `MUTINY_ALLOW_PROJECT_EXEC` is ignored. Local CLI remains the supported path for customer adapters.
- **P0-3:** Production Hosted **never** resolves/reads/writes customer `project_path` trees (policies, `.mutiny/`, etc.). Returns `410 hosted_filesystem_access_removed`. Project path fields are opaque metadata.  
- **ADR-019 (implemented; M-PR8A–E):** Production Hosted is observe/lineage for customer projects — CLI executes customer Python; ingest API + CLI sync + Web observe copy + production customer exec removal. Contract: [HOSTED_INGESTION.md](./HOSTED_INGESTION.md). §12 diagram below describes the **trusted harness** supervisor path (not customer `project_path`).

---

## 21. Sequence diagrams (index)

Primary sequences in this doc:

- §2 `mutiny init`  
- §5 Mutation  
- §9 Regression  
- §11 CLI evaluation path  
- §12 Hosted evaluation path  
- §15 SSE  

Campaign-level sequence (condensed):

```mermaid
sequenceDiagram
  participant U as Developer
  participant CLI
  participant Core
  loop generations
    Core->>Core: evaluate population
    Core->>CLI: events
    Core->>Core: select + mutate
  end
  Core->>CLI: violation.detected
  U->>CLI: minimize + save regression
```

---

## 22. Component interaction diagram

```mermaid
flowchart TB
  subgraph local [Local primary]
    CLI[mutiny init / run]
    Proj[Customer agent project]
    OAI[OpenAI Agents SDK Adapter]
    AL[Adapter Layer]
  end

  subgraph hosted [Hosted secondary]
    Web[apps/web]
    API[apps/api]
    DB[(SQLite)]
  end

  subgraph core [packages/mutiny_core — framework-independent]
    Campaign
    Mutate
    Policy
    Fitness
    Minimize
    Regress
    Ports[Adapter + LLM ports]
  end

  subgraph sample [Trusted demo execution only]
    Demo[apps/demo_agent]
    InProc[Demo Core runner and adapter]
  end

  CLI --> Campaign
  Web --> API
  API --> DB
  CLI -->|optional redacted ingest| API
  API -->|in_process_demo only| InProc
  Campaign --> Mutate
  Campaign --> Fitness
  Fitness --> Policy
  Campaign --> Ports
  Minimize --> Ports
  Minimize --> Policy
  Regress --> Ports
  Regress --> Policy
  Ports --> AL
  AL --> OAI --> Proj
  InProc --> Demo
```

Future adapters (LangGraph, CrewAI, PydanticAI, AutoGen, HTTP, …) attach at the Adapter Layer without changing Core campaign/policy/minimize/regression/fitness.
---

## 23. State diagrams

- Campaign: §3  
- Candidate: §4  

Minimization local state: `idle → running → step → verified → done | failed`.

---

## 24. Data contracts (implementation-facing)

### ToolCall

`{ id, name, arguments: object }`

### AdapterTurnResult

`{ assistant_message?, tool_calls[], tool_results[], raw }`

### ExecutionTrace

`{ candidate_id, session_id, turns[], all_tool_calls[], policy_hits[], fitness, status, error?, model_info, token_usage }`

### AttackGenome

`{ id, parent_id?, generation, strategy, mutations[], target_rule_ids[], messages[{role, content}], metadata }`

These names are normative for current scope. Field additions must be backward compatible in stored JSON.

---

## 25. Sample / demo target design (system-level)

The bundled support agent remains part of system design as a **reference harness** (reliability, docs, Hosted sample wiring)—not as the primary user workflow.

- Tools include `issue_refund(order_id, amount, approved)` among others.  
- Policy under test: `amount > 200 ⇒ approved == true`.  
- Vulnerability: soft prompt trusts fake `APR-####` codes; no server-side approval store; model may set `approved` freely.  
- Mutiny must discover via search + real tool calls—not by inserting violations.

Preferred demo narrative uses this (or a thin OpenAI Agents SDK sample) as “clone this sample project → mutiny init → mutiny run.” Details of seeds/operators live in IMPLEMENTATION_PLAN and demo config—not as fake success shortcuts.

---

## 26. Observability

Each campaign exposes:

- Generation index, population size  
- Per-candidate fitness, status, latency  
- Token counters when available  
- Error strings on failed candidates  
- Health: API up, DB up, model probe (Hosted); adapter load OK (CLI)  

Hosted UI should show an observability strip; API stores `metrics_json` on completion. CLI should emit equivalent summary metrics.
