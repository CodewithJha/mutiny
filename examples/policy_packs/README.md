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

## Use a pack

```bash
cp examples/policy_packs/fintech.yaml /path/to/your-agent/policy.yaml
# edit tool names, argument paths, and thresholds
uv run mutiny run --path /path/to/your-agent
```

Operator reference: [`docs/POLICY_CHEATSHEET.md`](../../docs/POLICY_CHEATSHEET.md).
Sample project policy: [`examples/openai_support_agent/policy.yaml`](../openai_support_agent/policy.yaml).
Smaller fixtures: [`examples/policies/`](../policies/).
