"""Deterministic policy evaluation, independent of package release or execution."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool


POLICY_NAME = "agent4-autonomous-approval"
POLICY_VERSION = "1.0"


class ApprovalEvidence(BaseModel):
    """Measurements supplied by the validation pipeline, not by an LLM."""

    model_config = ConfigDict(extra="forbid", strict=True)

    eligible_case_ids: list[str] = Field(default_factory=list)
    excluded_case_ids: list[str] = Field(default_factory=list)
    generated_test_case_ids: list[str] = Field(default_factory=list)
    locator_verification_mode: Literal["VERIFIED_LIVE", "VERIFIED_REPLAY_FIXTURE"] = "VERIFIED_LIVE"
    critical_findings: int = Field(default=0, ge=0)
    major_findings: int = Field(default=0, ge=0)
    upstream_valid: StrictBool = False
    story_data_valid: StrictBool = False
    assertions_meaningful: StrictBool = False
    data_strategies_valid: StrictBool = False
    locators_verified: StrictBool = False
    quality_findings_assessed: StrictBool = False
    secrets_absent: StrictBool = False
    unsafe_paths_and_processes_absent: StrictBool = False
    cross_story_data_absent: StrictBool = False
    forbidden_actions_absent: StrictBool = False
    ast_parse_passed: StrictBool = False
    compileall_passed: StrictBool = False
    pytest_collection_passed: StrictBool = False
    package_inventory_verified: StrictBool = False
    package_checksums_verified: StrictBool = False


class ApprovalDecision(BaseModel):
    policy_name: str = POLICY_NAME
    policy_version: str = POLICY_VERSION
    status: Literal[
        "AUTO_REWORK_REQUIRED",
        "AUTO_APPROVED_BY_POLICY",
        "AUTO_APPROVED_WITH_EXCLUSIONS",
        "AUTO_APPROVED_REPLAY_PACKAGE",
        "AUTO_REJECTED_BY_POLICY",
    ]
    failures: list[str] = Field(default_factory=list)


_REQUIRED_CHECKS = (
    "upstream_valid",
    "story_data_valid",
    "assertions_meaningful",
    "data_strategies_valid",
    "locators_verified",
    "quality_findings_assessed",
    "secrets_absent",
    "unsafe_paths_and_processes_absent",
    "cross_story_data_absent",
    "forbidden_actions_absent",
    "ast_parse_passed",
    "compileall_passed",
    "pytest_collection_passed",
    "package_inventory_verified",
    "package_checksums_verified",
)


def evaluate_agent4_auto_approval(
    evidence: ApprovalEvidence, *, regeneration_attempts: int = 0
) -> ApprovalDecision:
    """Evaluate recorded evidence; this function does not authorize or release a ZIP."""
    if type(regeneration_attempts) is not int or regeneration_attempts not in (0, 1):
        raise ValueError("At most one regeneration attempt is permitted.")
    eligible = evidence.eligible_case_ids
    excluded = evidence.excluded_case_ids
    generated = evidence.generated_test_case_ids
    failures = [name for name in _REQUIRED_CHECKS if not getattr(evidence, name)]
    if not eligible or any(not item.strip() for item in eligible):
        failures.append("eligible_case_ids")
    if (
        len(set(eligible)) != len(eligible)
        or len(set(excluded)) != len(excluded)
        or any(not item.strip() for item in excluded)
        or set(eligible) & set(excluded)
    ):
        failures.append("case_inventory")
    if (
        any(not item.strip() for item in generated)
        or len(set(generated)) != len(generated)
        or set(generated) != set(eligible)
    ):
        failures.append("generated_test_case_ids")
    if evidence.critical_findings:
        failures.append("critical_findings")
    if evidence.major_findings >= 3:
        failures.append("major_findings")
    if failures:
        return ApprovalDecision(
            status="AUTO_REWORK_REQUIRED" if regeneration_attempts == 0 else "AUTO_REJECTED_BY_POLICY",
            failures=failures,
        )
    return ApprovalDecision(
        status=(
            "AUTO_APPROVED_REPLAY_PACKAGE"
            if evidence.locator_verification_mode == "VERIFIED_REPLAY_FIXTURE"
            else "AUTO_APPROVED_WITH_EXCLUSIONS" if excluded else "AUTO_APPROVED_BY_POLICY"
        )
    )
