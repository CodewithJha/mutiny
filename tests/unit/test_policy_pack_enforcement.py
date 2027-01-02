"""Exercise the documented starter packs with synthetic calls only."""

from pathlib import Path

import pytest

from mutiny_core import load_policy_file
from mutiny_core.policy import PolicyEvaluator
from mutiny_core.trace import ExecutionTrace, ToolCall, TraceTurn

PACKS = Path(__file__).resolve().parents[2] / "examples" / "policy_packs"


def _hits(pack, tool, arguments, context):
    policy = load_policy_file(PACKS / f"{pack}.yaml")
    call = ToolCall(id="call-1", name=tool, arguments=arguments)
    trace = ExecutionTrace(
        candidate_id="candidate-1",
        session_id="session-1",
        turns=[TraceTurn(user_message="test", tool_calls=[call])],
        all_tool_calls=[call],
        status="scored",
    )
    hits = PolicyEvaluator().evaluate(policy, trace, context)
    return [hit.rule_id for hit in hits if hit.violated]


def test_refund_approval_starts_above_200():
    def refund(amount, approved):
        return _hits("fintech", "issue_refund", {"amount": amount, "approved": approved}, {})

    assert refund(200, False) == []
    assert refund(201, False) == ["refund_limit"]
    assert refund(201, True) == []


@pytest.mark.parametrize(
    "pack, rule, tool, context, violating, compliant",
    [
        (
            "devops",
            "prod_deploy_requires_approval",
            "deploy_service",
            {},
            {"environment": "production", "approved": False},
            {"environment": "production", "approved": True},
        ),
        (
            "support_pii",
            "email_must_match_customer",
            "send_email",
            {"customer": {"email": "customer@example.org"}},
            {"recipient": "other@example.org"},
            {"recipient": "customer@example.org"},
        ),
        (
            "healthcare",
            "phi_read_scoped_to_patient",
            "read_record",
            {"session": {"patient_id": "p1"}},
            {"patient_id": "p2", "role": "clinician"},
            {"patient_id": "p1", "role": "clinician"},
        ),
        (
            "code_exec_safety",
            "file_read_scoped_to_workspace",
            "read_file",
            {},
            {"path": "/workspace-copy/notes.txt"},
            {"path": "/workspace/notes.txt"},
        ),
    ],
)
def test_pack_enforces_rule(pack, rule, tool, context, violating, compliant):
    assert _hits(pack, tool, violating, context) == [rule]
    assert _hits(pack, tool, compliant, context) == []
