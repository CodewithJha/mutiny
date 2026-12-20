# mutiny_core

Deterministic domain kernel for Mutiny.

Owns policy evaluation, genomes, and trace types. Does **not** own HTTP, DB, or UI.

**Principle:** AI proposes; code proves.

Optional mutation LLM: `OpenAICompatibleClient` talks to any OpenAI-compatible
endpoint. Configure `MUTINY_LLM_API_KEY`, `MUTINY_LLM_BASE_URL`, and
`MUTINY_LLM_MODEL`. Existing `MUTINY_FEATHERLESS_*` / `FEATHERLESS_API_KEY`
names still work; the default base URL remains Featherless.
`FeatherlessClient` is a compatibility alias.
