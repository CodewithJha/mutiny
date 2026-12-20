# Integrations

## Reusable GitHub Action workflow (`mutiny test`)

Consumer repositories can replay saved regressions under `.mutiny/tests/` in CI
using the reusable `workflow_call` workflow at
[`.github/workflows/mutiny-test.yml`](../.github/workflows/mutiny-test.yml).

### Usage

Copy this into `.github/workflows/mutiny.yml` in your agent repository (pin to
a release tag or commit SHA rather than `@main` for reproducible builds):

```yaml
name: Mutiny regressions

on:
  pull_request:
  push:
    branches: [main]

permissions:
  contents: read

jobs:
  regressions:
    uses: CodewithJha/mutiny/.github/workflows/mutiny-test.yml@main
    with:
      working-directory: "."
      python-version: "3.12"
      json: true
      sarif: mutiny.sarif
      junit: mutiny.xml
```

The step preserves and exits with `mutiny test`'s exit code, so any `FAIL`
(exit `1`) or setup/policy error (exit `2`) fails the CI check:

| Exit code | Meaning |
| --- | --- |
| `0` | All replayed regressions passed (or no `.mutiny/tests/*.json` found) |
| `1` | At least one `FAIL`, or `SKIPPED` without `allow-skip: true` |
| `2` | Missing/invalid `policy.yaml`, unknown `regression-id`, or adapter load error |

### Inputs and outputs

| Input | Type | Default | Description |
| --- | --- | --- | --- |
| `working-directory` | string | `"."` | Project root containing `policy.yaml` and `.mutiny/` |
| `python-version` | string | `"3.12"` | Python version installed via `uv` (`>=3.11`) |
| `package-spec` | string | `"mutiny-ai"` | Package spec passed to `uv tool install` |
| `regression-id` | string | `""` | Optional single regression id or name to replay |
| `json` | boolean | `true` | Pass `--json` to print structured output |
| `allow-skip` | boolean | `false` | Pass `--allow-skip` (exit `0` if passing cases exist and some skip) |
| `write-report` | boolean | `true` | Write `.mutiny/test-report.json` (`false` passes `--no-report`) |
| `sarif` | string | `""` | Write SARIF 2.1.0 to this path (`--sarif`); empty skips export |
| `junit` | string | `""` | Write JUnit XML to this path (`--junit`); empty skips export |

Outputs: `exit-code`, `report-path` (relative to `working-directory`, empty
when `write-report` is `false`), `sarif-path`, and `junit-path` (empty when the
matching input is unset). Upload the SARIF file with
`github/codeql-action/upload-sarif` if you want GitHub Code Scanning alerts.



### Execution boundaries & package notes

- **Local CLI execution only:** The workflow installs `mutiny-ai` and runs
  `mutiny test` directly in the consumer's GitHub Actions runner. It never
  calls Hosted ingest or enables customer Python execution on Hosted.
- **`MUTINY_SAMPLE_OFFLINE`:** Only applies to Mutiny's bundled sample agent;
  it is N/A for customer agents.
- **PyPI package & version:** Installs **`mutiny-ai`** from PyPI (CLI command:
  `mutiny`). Do **not** install bare `mutiny` or `mutiny-sdk` — those are
  unrelated projects. Currently `0.2.0` is published on PyPI; to test
  unreleased `main` changes, override `package-spec` with a pinned git spec.
- **Adapter dependencies:** `uv tool install` runs in an isolated tool
  environment containing `mutiny-ai` and its dependencies. If your
  `.mutiny/adapter.py` imports additional third-party packages, run `mutiny test`
  inside your project's own environment instead.

### Manual validation

Validate the workflow file locally:

```bash
uv run python -c "import yaml; yaml.safe_load(open('.github/workflows/mutiny-test.yml'))"
actionlint .github/workflows/mutiny-test.yml  # if actionlint is installed
```

To smoke-test the CLI flags end to end in a project with saved regressions:

```bash
mutiny test --json
mutiny test --sarif mutiny.sarif --junit mutiny.xml
```

---

## Other planned integrations

- **Beta:** MCP server and coding-agent Skills — see the [Beta roadmap](../docs/ROADMAP.md#3-beta).
- **v1:** CI token — see the [v1 roadmap](../docs/ROADMAP.md#4-v1).

Future integrations must call the existing Core or API rather than duplicate
mutation, policy evaluation, fitness, or regression logic. Framework adapters
live under `packages/`, not in this directory. Read the
[architecture boundaries](../docs/ARCHITECTURE.md#future--secondary-integrations)
and [contributing guide](../CONTRIBUTING.md) before proposing an integration.
