import pytest

from agent_platform.agents.test_case_agent import TestCaseAgent
from agent_platform.agents.test_generation_agent import TestGenerationAgent
from agent_platform.models import Requirement, Scenario
from agent_platform.services.priority_policy import (
    apply_priority_policy,
    validate_priority_metadata,
)


ISSUE_PRIORITY_EXAMPLES = [
    ("KEY-1", "The one-way flight search reaches results with selected airports and a valid date.", "P1"),
    ("KEY-1", "Support traveller variants, cabin fallback, and no-inventory handling.", "P2"),
    ("KEY-1", "Minor report formatting and optional browser compatibility checks.", "P3"),
    ("KEY-2", "The round-trip search validates the selected itinerary and reaches results.", "P1"),
    ("KEY-2", "Support additional travellers, cabin fallback, and no-inventory behavior.", "P2"),
    ("KEY-2", "Noncritical reporting and optional browser compatibility enhancements.", "P3"),
    ("KEY-3", "Validate adult, child, and infant totals and cabin-class consistency.", "P1"),
    ("KEY-3", "Support additional valid traveller combinations and fallback classes.", "P2"),
    ("KEY-3", "Minor UI presentation and report formatting.", "P3"),
    ("KEY-4", "Reject identical source and destination cities before results can load.", "P1"),
    ("KEY-4", "Validate autocomplete behavior and the invalid-route message.", "P2"),
    ("KEY-4", "Minor screenshot and log formatting.", "P3"),
    ("KEY-5", "Reject a return date before the departure date.", "P1"),
    ("KEY-5", "Clarify the same-day round-trip boundary behavior.", "P2"),
    ("KEY-5", "Noncritical reporting and presentation improvements.", "P3"),
    ("KEY-6", "Validate core Results-page filters and sorting to preserve result integrity.", "P1"),
    ("KEY-6", "Cover database persistence, additional filter options, and evidence reporting.", "P2"),
    ("KEY-6", "Performance and reliability targets are TBD; verify optional compatibility later.", "P3"),
    ("KEY-7", "Verify dynamic fare and login popup; never submit passenger, payment, or booking actions.", "P1"),
    ("KEY-7", "Generate evidence, RTM, and support human defect review.", "P2"),
    ("KEY-7", "Broader non-functional requirements have no defined thresholds yet.", "P3"),
]


@pytest.mark.parametrize(("story_id", "text", "expected"), ISSUE_PRIORITY_EXAMPLES)
def test_priority_policy_distributes_each_issue_across_risk_tiers(
    story_id: str,
    text: str,
    expected: str,
):
    scenario = Scenario(
        id=f"{story_id}-TS-001",
        kind="Functional",
        name=text,
        description=text,
    )

    assessed = apply_priority_policy(story_id, scenario)

    assert assessed.priority == expected
    assert assessed.priority_reason
    assert assessed.priority_source == "BUSINESS_CRITICALITY_POLICY"
    assert assessed.primary_testing_type == "FUNCTIONAL"
    assert isinstance(assessed.secondary_testing_types, list)


def test_safety_boundaries_are_p1_and_tagged_as_safety_cases():
    scenario = Scenario(
        id="KEY-7-TS-001",
        kind="Negative",
        name="Stop before credentials",
        description="Do not submit login credentials, passenger details, or payment.",
    )

    assessed = apply_priority_policy("KEY-7", scenario)

    assert assessed.priority == "P1"
    assert assessed.primary_testing_type == "NEGATIVE"
    assert "SAFETY_BOUNDARY" in assessed.secondary_testing_types
    assert "SECURITY" in assessed.secondary_testing_types


def test_case_agent_carries_priority_metadata_from_scenario():
    requirement = Requirement(
        id="KEY-1-AC-001",
        requirement_type="AC",
        description="The one-way search shows results for the selected route.",
        source="Acceptance criterion 1",
    )
    scenario = TestGenerationAgent().run("KEY-1", [requirement])[0]

    case = TestCaseAgent().run("KEY-1", [scenario])[0]

    assert case.priority == scenario.priority
    assert case.priority_reason == scenario.priority_reason
    assert case.priority_rationale == scenario.priority_reason
    assert case.priority_source == "BUSINESS_CRITICALITY_POLICY"
    assert case.primary_testing_type == "FUNCTIONAL"
    assert isinstance(case.secondary_testing_types, list)
    validate_priority_metadata(case.model_dump())


@pytest.mark.parametrize(
    "metadata",
    [
        {"priority": None},
        {"priority": "P4"},
        {
            "priority": "P2",
            "priority_reason": "",
            "priority_source": "BUSINESS_CRITICALITY_POLICY",
            "primary_testing_type": "FUNCTIONAL",
            "secondary_testing_types": [],
        },
    ],
)
def test_priority_quality_gate_rejects_missing_or_unsupported_metadata(metadata):
    with pytest.raises(ValueError, match="Priority quality gate"):
        validate_priority_metadata(metadata)
