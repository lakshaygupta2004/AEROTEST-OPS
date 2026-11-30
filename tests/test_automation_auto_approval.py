import pytest
from pydantic import ValidationError

from agent_platform.services.automation_auto_approval import (
    ApprovalEvidence,
    _REQUIRED_CHECKS,
    evaluate_agent4_auto_approval,
)


def valid_evidence(**changes):
    values = {
        **{name: True for name in _REQUIRED_CHECKS},
        "eligible_case_ids": ["KEY-1-TC-001"],
        "generated_test_case_ids": ["KEY-1-TC-001"],
        **changes,
    }
    return ApprovalEvidence.model_validate(values)


def test_missing_evidence_never_approves():
    decision = evaluate_agent4_auto_approval(ApprovalEvidence())
    assert decision.status == "AUTO_REWORK_REQUIRED"
    assert set(_REQUIRED_CHECKS).issubset(decision.failures)


@pytest.mark.parametrize("check", _REQUIRED_CHECKS)
def test_every_required_check_is_mandatory(check):
    evidence = valid_evidence(**{check: False})
    first = evaluate_agent4_auto_approval(evidence)
    last = evaluate_agent4_auto_approval(evidence, regeneration_attempts=1)
    assert first.status == "AUTO_REWORK_REQUIRED"
    assert check in first.failures
    assert last.status == "AUTO_REJECTED_BY_POLICY"


def test_complete_evidence_and_exclusions():
    assert evaluate_agent4_auto_approval(valid_evidence()).status == "AUTO_APPROVED_BY_POLICY"
    partial = valid_evidence(excluded_case_ids=["KEY-1-TC-002"])
    assert evaluate_agent4_auto_approval(partial).status == "AUTO_APPROVED_WITH_EXCLUSIONS"


@pytest.mark.parametrize(
    "changes",
    [
        {"eligible_case_ids": []},
        {"generated_test_case_ids": []},
        {"generated_test_case_ids": ["KEY-1-TC-002"]},
        {"generated_test_case_ids": ["KEY-1-TC-001", "KEY-1-TC-001"]},
        {"excluded_case_ids": ["KEY-1-TC-001"]},
        {"critical_findings": 1},
        {"major_findings": 3},
    ],
)
def test_invalid_inventory_and_findings_do_not_approve(changes):
    assert evaluate_agent4_auto_approval(valid_evidence(**changes)).status == "AUTO_REWORK_REQUIRED"


def test_major_finding_threshold_and_regeneration_limit():
    assert evaluate_agent4_auto_approval(valid_evidence(major_findings=2)).status == "AUTO_APPROVED_BY_POLICY"
    with pytest.raises(ValueError, match="one regeneration"):
        evaluate_agent4_auto_approval(valid_evidence(), regeneration_attempts=2)
    with pytest.raises(ValueError, match="one regeneration"):
        evaluate_agent4_auto_approval(valid_evidence(), regeneration_attempts=True)


def test_evidence_does_not_coerce_boolean_or_accept_unknown_fields():
    with pytest.raises(ValidationError):
        valid_evidence(upstream_valid="true")
    with pytest.raises(ValidationError):
        valid_evidence(unknown_check=True)
