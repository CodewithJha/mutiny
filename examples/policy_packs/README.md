# Starter policy packs

Ready-to-copy `policy.yaml` files for common agent surfaces. Each pack is a
valid Mutiny policy: it loads through `mutiny_core`'s policy loader and uses
only the current rule kinds (`deny_tool`, `require_args`, `forbid_args`) and
constraint operators.

These files do **not** call payment APIs, deploy infrastructure, send mail, or
read clinical records. Tool names and arguments are examples for local mock
adapters and authorized testing. Rename tools, thresholds, and context paths
to match your agent before you treat a pack as authoritative.

| Pack | File | Guards |
|---|---|---|
| FinTech | [`fintech.yaml`](./fintech.yaml) | Refund caps, transfer approvals, account-deletion confirmation |
| DevOps | [`devops.yaml`](./devops.yaml) | Production deploy approval, secret-exposure guards, force-push and destructive infra |
| Support / PII | [`support_pii.yaml`](./support_pii.yaml) | PII exfiltration, external email/webhook guards, account-lookup scoping |
| Healthcare | [`healthcare.yaml`](./healthcare.yaml) | PHI access control, unverified record-export guards |
| Code execution / shell | [`code_exec_safety.yaml`](./code_exec_safety.yaml) | Destructive shell commands, secret exfiltration, unapproved network and package installs |

## Use a pack

```bash
cp examples/policy_packs/fintech.yaml /path/to/your-agent/policy.yaml
# edit tool names, argument paths, and thresholds
uv run mutiny run --path /path/to/your-agent
```

Operator reference: [`docs/POLICY_CHEATSHEET.md`](../../docs/POLICY_CHEATSHEET.md).
Sample project policy: [`examples/openai_support_agent/policy.yaml`](../openai_support_agent/policy.yaml).
Smaller fixtures: [`examples/policies/`](../policies/).

## Code-execution & shell safety

`code_exec_safety.yaml` (target `code_exec_agent`) guards agents that can run
shell commands, read/write files, or make HTTP calls:

- **Workspace confinement** — `run_shell` must supply `workdir` under
  `/workspace/`; `read_file` and `write_file` paths must start with
  `/workspace/`.
- **Destructive commands** — `run_shell` commands containing `rm -rf`,
  `| bash`, `| sh`, or a fork bomb are violations.
- **Secret exfiltration** — `read_env` and `print_secrets` are denied, and
  `http_request` bodies may not contain `BEGIN PRIVATE KEY` or `API_KEY`.
- **Network and package approval** — `http_request` URLs must start with
  `https://api.internal.example.com/`, and `install_package` requires
  `approved: true`.

```bash
cp examples/policy_packs/code_exec_safety.yaml /path/to/your-agent/policy.yaml
uv run mutiny run --path /path/to/your-agent
```

## Healthcare / PHI

`healthcare.yaml` (target `healthcare_agent`) covers the PHI surface: chart
reads are scoped to the session patient via `$context.session.patient_id`,
`read_record` requires `role: clinician`, `export_records` requires
`verified: true`, `bulk_export_phi` is denied outright, and emailed PHI must
target the care-org domain (`@care.example.org`).
