# Running `mutiny test` in CI

Mutiny ships a reusable GitHub Actions workflow that replays your saved
regressions (`.mutiny/tests/`) in a CI runner:

- Workflow: [`.github/workflows/mutiny-test.yml`](../.github/workflows/mutiny-test.yml)
- Runs entirely in your CI runner; it does **not** call Hosted ingest or execute
  customer code on Hosted.

## Reusable workflow

Call it as a job in your agent repository:

```yaml
name: Mutiny

on:
  pull_request:
  push:
    branches: [main]

jobs:
  mutiny:
    uses: CodewithJha/mutiny/.github/workflows/mutiny-test.yml@main
    with:
      working-directory: .
      python-version: "3.12"
      package-spec: mutiny-ai
```

The job fails when `mutiny test` exits non-zero (a failing regression, an
unexpected skip, or a malformed test file).

### Inputs

| Input | Default | What it does |
|---|---|---|
| `working-directory` | `.` | Project root containing `policy.yaml` and `.mutiny/` |
| `python-version` | `3.12` | Python installed via `uv` (must be `>=3.11`) |
| `package-spec` | `mutiny-ai` | Package spec installed with `uv tool install` (use a git or local path before the PyPI release is available) |
| `regression-id` | empty | Replay one regression id or name |
| `json` | `true` | Pass `--json` for a structured report on stdout |
| `allow-skip` | `false` | Pass `--allow-skip` so skipped regressions do not fail the run |
| `write-report` | `true` | Write `.mutiny/test-report.json` (otherwise `--no-report`) |
| `sarif` | empty | Write a SARIF 2.1.0 report to this path (`--sarif`) |
| `junit` | empty | Write a JUnit XML report to this path (`--junit`) |

### Outputs

| Output | Meaning |
|---|---|
| `exit-code` | Exit code from `mutiny test` (`0` pass, `1` fail or unexpected skip, `2` error) |
| `report-path` | Path to `.mutiny/test-report.json` relative to `working-directory` (empty if `write-report` is false) |
| `sarif-path` | Path to the SARIF report (empty if `sarif` is unset) |
| `junit-path` | Path to the JUnit XML report (empty if `junit` is unset) |

Report files live in the reusable job's workspace. To upload them as GitHub
artifacts or publish SARIF to Code Scanning, run the steps directly in your
workflow:

```yaml
name: Mutiny

on:
  pull_request:

permissions:
  contents: read
  security-events: write

jobs:
  mutiny:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
        with:
          persist-credentials: false
      - uses: astral-sh/setup-uv@v6
      - run: uv tool install mutiny-ai
      - name: Replay regressions
        run: mutiny test --sarif mutiny.sarif --junit mutiny.xml
      - name: Upload SARIF
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: mutiny.sarif
      - name: Upload JUnit
        if: always()
        uses: actions/upload-artifact@v4
        with:
          name: mutiny-junit
          path: mutiny.xml
```

See [`CLI.md`](./CLI.md) for the full `mutiny test` flag reference and report
formats.
