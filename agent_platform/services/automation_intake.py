from __future__ import annotations

import re
from typing import Any


_ELIGIBLE_CLASSES = {"Automatable", "Live-Inventory Dependent", "Database Dependent"}
_DATA_SOURCES = {
    "FEATURE_EXAMPLES", "WORKBOOK_VERIFIED", "GENERATED_RELATIVE_DATE",
    "DYNAMIC_RUNTIME", "CONFIGURATION", "REPLAY_FIXTURE", "JIRA",
}
_REQUIRED_ACTIONS = {
    "A4-EXC-001": "Resolve the clarification and regenerate the test case.",
    "A4-EXC-002": "Confirm whether this case is an automation candidate.",
    "A4-EXC-003": "Provide a supported classification and an approved scope.",
    "A4-EXC-004": "Provide numbered actions with observable step outcomes.",
    "A4-EXC-005": "Clarify the objective and expected outcome.",
    "A4-EXC-006": "Provide an approved test-data strategy.",
    "A4-EXC-007": "Repair and validate the requirement and scenario links.",
    "A4-EXC-008": "Remove actions outside the approved public safety boundary.",
}
_UNSAFE_ACTION = re.compile(
    r"\b(?:payment|checkout|purchase|refund|cancellation|cancel)\b"
    r"|\b(?:confirm|complete|submit|place)\s+(?:the\s+)?(?:booking|reservation)\b"
    r"|\b(?:enter|type|submit|provide|fill)\s+(?:the\s+)?"
    r"(?:login\s+)?(?:credentials|password|username|passenger|identity)\b",
    re.IGNORECASE,
)


def assess_intake(
    bundle: dict[str, list[dict[str, Any]]],
    *,
    upstream_artifact_id: str = "",
) -> dict[str, Any]:
    """Assess structured input only; this does not approve automation or prove source grounding."""
    scenarios = {item["id"]: item for item in bundle["scenarios"]}
    requirements = {item["id"]: item for item in bundle["requirements"]}
    items = []
    for case in bundle["test_cases"]:
        reasons: list[dict[str, str]] = []

        def exclude(code: str, message: str) -> None:
            reasons.append({
                "code": code, "reason": message, "required_action": _REQUIRED_ACTIONS[code]
            })

        if case.get("status") != "Ready":
            exclude("A4-EXC-001", "Case is not Ready.")
        if case.get("automation_candidate") is not True:
            exclude("A4-EXC-002", "Case is not an automation candidate.")
        classification = case.get("automation_classification")
        if classification not in _ELIGIBLE_CLASSES:
            exclude(
                "A4-EXC-003",
                "Classification is not supported, or a partial automation scope is not defined.",
            )
        steps = case.get("steps") or []
        if not steps or any(
            step.get("step_number") != index
            or not str(step.get("action") or "").strip()
            or not str(step.get("expected_observation") or "").strip()
            for index, step in enumerate(steps, 1)
        ):
            exclude("A4-EXC-004", "Steps must be consecutively numbered and observable.")
        if not str(case.get("expected_result") or "").strip() or not str(case.get("objective") or "").strip():
            exclude("A4-EXC-005", "An objective and observable expected result are required.")
        strategy = case.get("test_data_strategy") or {}
        if strategy.get("source") not in _DATA_SOURCES:
            exclude("A4-EXC-006", "An approved test-data strategy is required.")
        scenario = scenarios.get(case["scenario_id"])
        linked = case.get("requirement_ids") or []
        scenario_requirements = set(scenario.get("requirement_ids", [])) if scenario else set()
        if not linked or not scenario or scenario.get("status", "Ready") != "Ready" or (
            not scenario_requirements.issubset(requirements)
        ) or not set(linked).issubset(scenario_requirements) or any(
            req_id not in requirements or requirements[req_id].get("status", "Ready") != "Ready"
            for req_id in linked
        ):
            exclude("A4-EXC-007", "Valid links to Ready source requirements and a Ready scenario are required.")
        if any(_UNSAFE_ACTION.search(str(step.get("action", ""))) for step in steps):
            exclude("A4-EXC-008", "A step may cross the pre-authentication safety boundary.")
        if case.get("clarification"):
            exclude("A4-EXC-001", "An unresolved clarification is recorded.")
        items.append({
            "test_case_id": case["id"],
            "status": "EXCLUDED" if reasons else "CANDIDATE_REQUIRES_REVIEW",
            "upstream_artifact_id": upstream_artifact_id,
            "reasons": reasons,
        })
    candidates = sum(item["status"] == "CANDIDATE_REQUIRES_REVIEW" for item in items)
    return {
        "status": "STRUCTURAL_SCREENING_COMPLETE",
        "candidate_count": candidates,
        "excluded_count": len(items) - candidates,
        "cases": items,
        "limitations": [
            "Source grounding, semantic eligibility, cross-story data, and live locators are not verified.",
            "No case is authorized for code generation, execution, or packaging by this assessment.",
        ],
    }
