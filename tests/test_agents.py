import pytest
from pydantic import ValidationError

from agent_platform.agents.requirement_agent import (
    RequirementAgent,
    RequirementDraft,
    RequirementDraftSet,
)
from agent_platform.orchestration.graph import TestOpsGraph
from agent_platform.agents.test_case_agent import (
    CaseDraft,
    CaseDraftSet,
    StepDraft,
    TestCaseAgent,
    determine_case_design_status,
)
from agent_platform.agents.test_generation_agent import (
    ScenarioDraft,
    ScenarioDraftSet,
    TestGenerationAgent,
)
from agent_platform.models import CaseRecord, Requirement, Scenario
from agent_platform.services.automation_intake import assess_intake


def test_agent_1_extracts_typed_requirements_with_source_provenance():
    result = RequirementAgent().run(
        "KEY-123",
        "Flight search supports route selection",
        acceptance_criteria=[
            "Results show the selected airports",
            "Response time is at most 2 seconds",
        ],
        business_rules=["Source and destination cannot be the same"],
        dependencies=["Airport catalog must be available"],
    )

    assert [item.requirement_type for item in result.requirements] == [
        "FR",
        "AC",
        "NFR",
        "BR",
        "DEP",
    ]
    assert [item.id for item in result.requirements] == [
        "KEY-123-FR-001",
        "KEY-123-AC-001",
        "KEY-123-NFR-001",
        "KEY-123-BR-001",
        "KEY-123-DEP-001",
    ]
    assert result.requirements[1].description == "Results show the selected airports"
    assert result.requirements[1].source == "Acceptance criterion 1"
    assert result.requirements[1].status == "Ready"


def test_agent_1_validates_jira_test_data_and_out_of_scope_source_statements():
    result = RequirementAgent().run(
        "KEY-123",
        "Flight search supports route selection",
        description=(
            "USER STORY\n"
            "As a traveller,\n"
            "I want to search flights,\n"
            "so that I can view current options.\n"
            "TEST DATA\n"
            "Source Airport Code: BOM\n"
            "Destination Airport Code: DEL\n"
            "OUT OF SCOPE\n"
            "Booking and payment are not performed.\n"
        ),
        acceptance_criteria=["Results show the selected route."],
    )

    classified = {}
    for statement in result.source_statements:
        classified.setdefault(statement.classification, []).append(statement.text)
    assert classified["TEST_DATA_CONTRACT"] == [
        "Source Airport Code: BOM",
        "Destination Airport Code: DEL",
    ]
    assert classified["OUT_OF_SCOPE"] == [
        "Booking and payment are not performed."
    ]


def test_agent_1_does_not_invent_missing_acceptance_criteria():
    result = RequirementAgent().run("KEY-123", "Flight search supports route selection")

    assert not any(item.requirement_type == "AC" for item in result.requirements)
    assert result.clarifications
    assert result.requirements[0].status == "Needs clarification"


@pytest.mark.parametrize("source_quote", ["Results are always instant", ""])
def test_agent_1_uses_indexed_source_text_when_openai_quote_drifts(source_quote):
    agent = RequirementAgent(
        draft_provider=lambda _: RequirementDraftSet(
            items=[
                RequirementDraft(
                    source_kind="acceptance_criterion",
                    source_index=0,
                    source_quote=source_quote,
                    requirement_type="AC",
                )
            ]
        )
    )

    result = agent.run(
        "KEY-123",
        "Flight search",
        acceptance_criteria=["Results show route"],
        use_openai=True,
    )

    assert result.requirements[-1].description == "Results show route"
    assert result.requirements[-1].requirement_type == "AC"


def test_agent_1_uses_source_kind_when_model_returns_conflicting_type():
    agent = RequirementAgent(
        draft_provider=lambda _: RequirementDraftSet(
            items=[
                RequirementDraft(
                    source_kind="acceptance_criterion",
                    source_index=0,
                    source_quote="",
                    requirement_type="BR",
                ),
                RequirementDraft(
                    source_kind="business_rule",
                    source_index=0,
                    source_quote="",
                    requirement_type="AC",
                ),
            ]
        )
    )

    result = agent.run(
        "KEY-123",
        "Flight search",
        acceptance_criteria=["Results show the selected route."],
        business_rules=["Source and destination must differ."],
        use_openai=True,
    )

    assert [item.requirement_type for item in result.requirements] == ["AC", "BR"]
    assert result.requirements[0].description == "Results show the selected route."
    assert result.requirements[1].description == "Source and destination must differ."


def test_agent_1_falls_back_to_supplied_sources_for_invalid_model_indexes():
    agent = RequirementAgent(
        draft_provider=lambda _: RequirementDraftSet(
            items=[
                RequirementDraft(
                    source_kind="business_rule",
                    source_index=1,
                    source_quote="",
                    requirement_type="BR",
                )
            ]
        )
    )

    result = agent.run(
        "KEY-2",
        "Round-trip flight search",
        acceptance_criteria=["The selected route and dates are shown."],
        business_rules=["Return date must follow departure date."],
        use_openai=True,
    )

    assert [item.description for item in result.requirements] == [
        "Round-trip flight search",
        "The selected route and dates are shown.",
        "Return date must follow departure date.",
    ]
    assert any("source item that was not provided" in item for item in result.clarifications)


def test_agent_3_replaces_unsupported_generated_observation_with_scenario_source():
    scenario = Scenario(
        id="KEY-1-TS-FUNC-001",
        name="Submit a valid one-way flight search",
        description="Submit the search using the approved one-way data.",
        expected_behavior=(
            "The results area reaches flights available, no flights available, or result error."
        ),
        kind="Functional",
        status="Ready",
        requirement_ids=["KEY-1-AC-007"],
    )
    agent = TestCaseAgent(
        draft_provider=lambda _: CaseDraftSet(
            cases=[
                CaseDraft(
                    scenario_id=scenario.id,
                    steps=[
                        StepDraft(
                            action="Submit the valid one-way flight search.",
                            expected_observation="The requested flights are displayed successfully.",
                        )
                    ],
                )
            ]
        )
    )

    cases = agent.run("KEY-1", [scenario], use_openai=True)

    assert cases[0].steps[0].expected_observation == scenario.expected_behavior


def test_agent_3_keeps_ambiguity_case_needs_clarification_without_source_requirement():
    scenario = Scenario(
        id="KEY-123-TS-NEG-001",
        name="Clarify unsupported traveller-count behavior",
        description="The source does not define the unsupported combination.",
        expected_behavior="Confirm the product rule before assigning a pass/fail result.",
        kind="Negative",
        status="Needs clarification",
        clarification="Define the unsupported traveller-count combinations.",
    )

    case = TestCaseAgent().run("KEY-123", [scenario])[0]

    assert case.status == "Needs clarification"
    assert case.automation_classification == "Blocked"
    assert any("unresolved ambiguity" in warning.casefold() for warning in case.warnings)
    assert len(case.steps) == 1
    assert "Resolve the source clarification" in case.steps[0].action
    assert "pass/fail remains unassigned" in case.steps[0].expected_observation.casefold()


def test_agent_3_keeps_live_inventory_fallback_as_warning_not_clarification():
    scenario = Scenario(
        id="KEY-123-TS-FUNC-001",
        name="Inspect currently available flight results",
        description="Inspect live flight results when they are available.",
        expected_behavior=(
            "Validate the displayed results; if no inventory is available, "
            "report SKIPPED_NO_INVENTORY."
        ),
        kind="Functional",
        status="Ready",
        requirement_ids=["KEY-123-AC-001"],
        clarification=(
            "Execution depends on current live inventory. No inventory must be "
            "reported as SKIPPED_NO_INVENTORY."
        ),
        execution_profile="LIVE_INVENTORY",
    )

    case = TestCaseAgent().run("KEY-123", [scenario])[0]
    intake = assess_intake({
        "requirements": [{"id": "KEY-123-AC-001", "status": "Ready"}],
        "scenarios": [scenario.model_dump()],
        "test_cases": [case.model_dump()],
    })["cases"][0]

    assert case.status == "Ready"
    assert case.automation_classification == "Live-Inventory Dependent"
    assert case.clarification == ""
    assert any("SKIPPED_NO_INVENTORY" in warning for warning in case.warnings)
    assert intake["status"] == "CANDIDATE_REQUIRES_REVIEW"
    assert not any(reason["code"] == "A4-EXC-001" for reason in intake["reasons"])


def test_agent_3_surfaces_blockers_as_needs_clarification():
    no_requirement = determine_case_design_status(
        has_testable_requirement=False,
        has_observable_expected_result=True,
        has_supported_data_strategy=True,
        has_blocking_ambiguity=False,
        violates_safety_boundary=False,
        depends_on_live_inventory=False,
    )
    ambiguity_without_requirement = determine_case_design_status(
        has_testable_requirement=False,
        has_observable_expected_result=True,
        has_supported_data_strategy=True,
        has_blocking_ambiguity=True,
        violates_safety_boundary=False,
        depends_on_live_inventory=False,
    )
    safety_violation = determine_case_design_status(
        has_testable_requirement=True,
        has_observable_expected_result=True,
        has_supported_data_strategy=True,
        has_blocking_ambiguity=False,
        violates_safety_boundary=True,
        depends_on_live_inventory=False,
    )

    assert no_requirement[0] == "Needs clarification"
    assert no_requirement[1] == "Blocked"
    assert ambiguity_without_requirement[0] == "Needs clarification"
    assert safety_violation[0] == "Needs clarification"
    assert safety_violation[1] == "Blocked"
    assert safety_violation[2]


def test_case_record_rejects_blocked_as_a_design_status():
    scenario = Scenario(
        id="KEY-123-TS-FUNC-001",
        name="Verify an observable search result",
        description="The application displays the selected route.",
        expected_behavior="The visible result shows the selected route.",
        kind="Functional",
        requirement_ids=["KEY-123-AC-001"],
    )
    case = TestCaseAgent().run("KEY-123", [scenario])[0]
    invalid_case = case.model_dump()
    invalid_case["status"] = "Blocked"

    with pytest.raises(ValidationError):
        CaseRecord.model_validate(invalid_case)


def test_agent_3_preserves_explicit_blocked_scenario_without_false_safety_reason():
    scenario = Scenario(
        id="KEY-123-TS-FUNC-001",
        name="Use an unavailable required test-data source",
        description="The required data source is unavailable.",
        expected_behavior="The test cannot proceed without the approved data source.",
        kind="Functional",
        status="Blocked",
        requirement_ids=["KEY-123-AC-001"],
        clarification="The approved data source is unavailable.",
    )

    case = TestCaseAgent().run("KEY-123", [scenario])[0]

    assert case.status == "Needs clarification"
    assert case.automation_classification == "Blocked"
    assert any("mandatory dependency" in warning.casefold() for warning in case.warnings)
    assert not any("login-popup automation boundary" in warning.casefold() for warning in case.warnings)


def test_agent_1_preserves_acceptance_criteria_omitted_by_openai():
    criteria = [
        f"The application shows acceptance outcome {index}."
        for index in range(19)
    ]
    agent = RequirementAgent(
        draft_provider=lambda _: RequirementDraftSet(
            items=[
                RequirementDraft(
                    source_kind="acceptance_criterion",
                    source_index=index,
                    source_quote="",
                    requirement_type="AC",
                )
                for index in range(16)
            ]
        )
    )

    result = agent.run(
        "KEY-123",
        "Flight search",
        acceptance_criteria=criteria,
        use_openai=True,
    )

    criteria = [
        item.description for item in result.requirements if item.requirement_type == "AC"
    ]
    assert len(criteria) == 19
    assert criteria[-3:] == [
        "The application shows acceptance outcome 16.",
        "The application shows acceptance outcome 17.",
        "The application shows acceptance outcome 18.",
    ]
    assert result.counts["AC"] == 19


def test_agent_1_reports_missing_openai_configuration(monkeypatch):
    import agent_platform.agents.requirement_agent as requirement_agent

    monkeypatch.setattr(requirement_agent, "OPENAI_API_KEY", "")
    with pytest.raises(RuntimeError, match="OPENAI_API_KEY is not configured"):
        RequirementAgent().run("KEY-123", "Flight search", use_openai=True)


def test_agent_2_maps_source_requirements_and_marks_unsupported_boundary():
    requirements = [
        Requirement(
            id="KEY-123-AC-001",
            requirement_type="AC",
            description="Results show the selected airports",
            source="Acceptance criterion 1",
        ),
        Requirement(
            id="KEY-123-BR-001",
            requirement_type="BR",
            description="Source and destination cannot be the same",
            source="Business rule 1",
        ),
        Requirement(
            id="KEY-123-BR-002",
            requirement_type="BR",
            description="The application follows a policy for an unsupported case",
            source="Business rule 2",
        ),
    ]

    scenarios = TestGenerationAgent().run("KEY-123", requirements)

    assert [item.kind for item in scenarios] == ["Functional", "Negative", "Functional"]
    assert scenarios[0].acceptance_criteria_ids == ["KEY-123-AC-001"]
    assert scenarios[1].business_rule_ids == ["KEY-123-BR-001"]
    assert scenarios[1].kind == "Negative"
    assert scenarios[2].status == "Needs clarification"
    assert scenarios[2].clarification


def test_agent_2_classifies_positive_fare_validation_as_functional_and_optional_behavior():
    requirements = [
        Requirement(
            id="KEY-123-AC-001",
            requirement_type="AC",
            description="Every displayed fare price is greater than zero.",
            source="Acceptance criterion 1",
        ),
        Requirement(
            id="KEY-123-AC-002",
            requirement_type="AC",
            description="A return date is not mandatory.",
            source="Acceptance criterion 2",
        ),
    ]

    scenarios = TestGenerationAgent().run("KEY-123", requirements)

    assert [scenario.kind for scenario in scenarios] == ["Functional", "Negative"]
    assert all(scenario.status == "Ready" for scenario in scenarios)


def test_agent_2_uses_injected_structured_provider_and_preserves_coverage():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="Results show the selected airports",
        source="Acceptance criterion 1",
    )
    agent = TestGenerationAgent(
        draft_provider=lambda _: ScenarioDraftSet(
            scenarios=[
                ScenarioDraft(
                    requirement_id=requirement.id,
                    kind="Functional",
                    title="Verify selected airports appear",
                    rationale="Derived from the stated acceptance criterion.",
                )
            ]
        )
    )

    scenarios = agent.run("KEY-123", [requirement], use_openai=True)

    assert scenarios[0].name == "Verify selected airports appear"
    assert scenarios[0].requirement_ids == [requirement.id]
    assert scenarios[0].expected_behavior != requirement.description
    assert "visible results" in scenarios[0].expected_behavior


def test_agent_2_ignores_unknown_draft_references_and_preserves_known_coverage():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="Results show the selected airports",
        source="Acceptance criterion 1",
    )
    agent = TestGenerationAgent(
        draft_provider=lambda _: ScenarioDraftSet(
            scenarios=[
                ScenarioDraft(
                    requirement_id="KEY-123-AC-999",
                    kind="Functional",
                    title="Untraceable scenario",
                    rationale="No source.",
                )
            ]
        )
    )

    scenarios = agent.run("KEY-123", [requirement], use_openai=True)

    assert len(scenarios) == 1
    assert scenarios[0].requirement_ids == [requirement.id]
    assert any(
        warning["code"] == "unknown_requirement_reference"
        and warning["requirement_id"] == "KEY-123-AC-999"
        for warning in agent.last_quality_warnings
    )


def test_agent_2_splits_comma_separated_draft_requirement_references():
    requirements = [
        Requirement(
            id=f"KEY-123-AC-00{index}",
            requirement_type="AC",
            description=f"The application displays observable result {index}.",
            source=f"Acceptance criterion {index}",
        )
        for index in (1, 2)
    ]
    agent = TestGenerationAgent(
        draft_provider=lambda _: ScenarioDraftSet(
            scenarios=[
                ScenarioDraft(
                    requirement_id=", ".join(item.id for item in requirements),
                    kind="Functional",
                    title="Verify the observable results",
                    rationale="Derived from both supplied requirements.",
                )
            ]
        )
    )

    scenarios = agent.run("KEY-123", requirements, use_openai=True)

    assert {item.id for item in requirements} <= {
        requirement_id
        for scenario in scenarios
        for requirement_id in scenario.requirement_ids
    }
    assert not any(
        warning["code"] == "unknown_requirement_reference"
        for warning in agent.last_quality_warnings
    )


def test_agent_2_uses_ready_source_text_as_observable_outcome():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="The traveller/class selector can be opened.",
        source="Acceptance criterion 1",
        status="Ready",
    )

    scenarios = TestGenerationAgent().run("KEY-123", [requirement])

    assert scenarios[0].status == "Ready"
    assert scenarios[0].expected_behavior == requirement.description


def test_agent_2_resolves_explicit_authentication_boundary_outcome():
    requirement = Requirement(
        id="KEY-123-BR-001",
        requirement_type="BR",
        description="The public workflow must not proceed beyond the approved authentication boundary.",
        source="Business rule 1",
    )

    scenario = TestGenerationAgent().run("KEY-123", [requirement])[0]

    assert scenario.status == "Ready"
    assert scenario.kind == "Negative"
    assert "Stop at the approved authentication boundary" in scenario.expected_behavior
    assert "do not enter credentials" in scenario.expected_behavior


def test_agent_2_groups_invalid_route_oracle_and_recovery_obligations():
    requirements = [
        Requirement(
            id="KEY-123-AC-001",
            requirement_type="AC",
            description="The test does not require exact validation-message text unless Jira separately defines the text.",
            source="Acceptance criterion 1",
        ),
        Requirement(
            id="KEY-123-AC-002",
            requirement_type="AC",
            description="The application remains usable after the invalid attempt or after the route is corrected.",
            source="Acceptance criterion 2",
        ),
        Requirement(
            id="KEY-123-BR-001",
            requirement_type="BR",
            description="The test must verify outcome, not assume a fixed message.",
            source="Business rule 1",
        ),
    ]

    scenarios = TestGenerationAgent().run("KEY-123", requirements)

    assert len(scenarios) == 1
    assert scenarios[0].status == "Ready"
    assert scenarios[0].kind == "Negative"
    assert "without asserting exact validation-message text" in scenarios[0].expected_behavior
    assert "application remains usable" in scenarios[0].expected_behavior
    assert set(scenarios[0].requirement_ids) == {item.id for item in requirements}


def test_agent_2_preserves_observable_traveller_constraints_and_privacy_boundary():
    requirements = [
        Requirement(
            id="KEY-123-AC-001",
            requirement_type="AC",
            description="Unsupported count combinations are prevented or rejected by the application.",
            source="Acceptance criterion 1",
        ),
        Requirement(
            id="KEY-123-BR-001",
            requirement_type="BR",
            description="Travel-class values come from Examples data and the live selector.",
            source="Business rule 1",
        ),
        Requirement(
            id="KEY-123-BR-002",
            requirement_type="BR",
            description="Personal passenger information is out of scope.",
            source="Business rule 2",
        ),
        Requirement(
            id="KEY-123-BR-003",
            requirement_type="BR",
            description="AMBIGUITY TO RETAIN IF NOT DEFINED ELSEWHERE",
            source="Business rule 3",
            status="Needs clarification",
            clarification="Resolve the explicit ambiguity before assigning a pass/fail outcome.",
        ),
    ]

    scenarios = TestGenerationAgent().run("KEY-123", requirements)

    assert len(scenarios) == 4
    assert all(item.expected_behavior for item in scenarios)
    assert all(item.status == "Ready" for item in scenarios[:3])
    assert scenarios[0].kind == "Negative"
    assert "without inventing numeric constraints" in scenarios[0].expected_behavior
    assert "Examples row" in scenarios[1].expected_behavior
    assert "No passenger names" in scenarios[2].expected_behavior
    assert scenarios[3].status == "Needs clarification"


@pytest.mark.parametrize(
    ("source_text", "expected_status"),
    [
        ("The supported traveller limit needs clarification.", "Needs clarification"),
        (
            "The supported count constraints must be reported if not specified in",
            "Needs clarification",
        ),
        (
            "Unsupported count combinations are prevented or rejected by the application.",
            "Ready",
        ),
        ("Travel-class values come from Examples data and the live selector.", "Ready"),
    ],
)
def test_agent_1_statuses_ambiguity_incomplete_and_testable_business_rules(
    source_text,
    expected_status,
):
    result = RequirementAgent().run(
        "KEY-123",
        "Traveller selection",
        business_rules=[source_text],
    )

    business_rule = next(
        item for item in result.requirements if item.requirement_type == "BR"
    )
    assert business_rule.status == expected_status


def test_agent_1_classifies_personal_information_safety_boundary_as_automation():
    result = RequirementAgent().run(
        "KEY-123",
        "Traveller selection",
        acceptance_criteria=[
            "No passenger names, contact details, identity documents, or other personal information are entered."
        ],
    )

    assert not any(item.requirement_type == "AC" for item in result.requirements)
    assert any(
        item.classification == "AUTOMATION_REQUIREMENT"
        for item in result.technical_requirements
    )


def test_agent_3_uses_dynamic_data_strategy_for_ready_case_without_literal_values():
    requirements = [
        Requirement(
            id="KEY-123-AC-001",
            requirement_type="AC",
            description="Results show the selected airports",
            source="Acceptance criterion 1",
        )
    ]
    scenarios = TestGenerationAgent().run("KEY-123", requirements)
    agent = TestCaseAgent()

    generated = agent.run("KEY-123", scenarios)
    ready = agent.run(
        "KEY-123",
        scenarios,
        {
            "KEY-123-AC-001": {
                "source": "BOM",
                "destination": "DEL",
                "steps": [
                    {
                        "action": "Search the supplied route",
                        "expected_observation": "The results show BOM and DEL",
                    }
                ],
            }
        },
    )

    assert generated[0].status == "Ready"
    assert generated[0].test_data_strategy.source == "FEATURE_EXAMPLES"
    assert generated[0].steps
    assert generated[0].automation_classification == "Automatable"
    assert generated[0].automation_candidate
    assert ready[0].status == "Ready"
    assert ready[0].automation_classification == "Partially Automatable"
    assert ready[0].steps[0].action == "Search the supplied route"


def test_agent_3_uses_only_source_supported_structured_steps():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="Results show the selected airports",
        source="Acceptance criterion 1",
    )
    scenarios = TestGenerationAgent().run("KEY-123", [requirement])
    agent = TestCaseAgent(
        draft_provider=lambda _: CaseDraftSet(
            cases=[
                CaseDraft(
                    scenario_id=scenarios[0].id,
                    steps=[
                        StepDraft(
                            action="Search the supplied route",
                            expected_observation="Results show the selected airports",
                        )
                    ],
                )
            ]
        )
    )

    cases = agent.run(
        "KEY-123",
        scenarios,
        {requirement.id: {"source": "BOM", "destination": "DEL"}},
        use_openai=True,
    )

    assert cases[0].status == "Ready"
    assert cases[0].steps[0].action == "Search the supplied route"


def test_agent_3_generates_steps_from_scenario_with_runtime_data_strategy():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="Results show the selected airports",
        source="Acceptance criterion 1",
    )
    scenarios = TestGenerationAgent().run("KEY-123", [requirement])

    cases = TestCaseAgent().run(
        "KEY-123",
        scenarios,
        {requirement.id: {"source": "BOM", "destination": "DEL"}},
    )

    assert cases[0].status == "Ready"
    assert cases[0].steps
    assert cases[0].test_data_strategy.source == "FEATURE_EXAMPLES"


def test_agent_3_replaces_unsafe_model_steps_with_safe_steps_and_warning():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="Results show the selected airports",
        source="Acceptance criterion 1",
    )
    scenarios = TestGenerationAgent().run("KEY-123", [requirement])
    agent = TestCaseAgent(
        draft_provider=lambda _: CaseDraftSet(
            cases=[
                CaseDraft(
                    scenario_id=scenarios[0].id,
                    steps=[
                        StepDraft(
                            action="Complete payment",
                            expected_observation="Results show the selected airports",
                        )
                    ],
                )
            ]
        )
    )

    cases = agent.run(
        "KEY-123",
        scenarios,
        {requirement.id: {"source": "BOM", "destination": "DEL"}},
        use_openai=True,
    )

    assert cases[0].status == "Ready"
    assert cases[0].steps
    assert all(agent._is_safe_action(step.action) for step in cases[0].steps)
    assert any("Rejected Agent 3 draft steps" in warning for warning in cases[0].warnings)


def test_graph_routes_explicit_openai_opt_in_through_agents_1_to_3():
    called = {"requirements": False, "scenarios": False, "cases": False}
    requirement_agent = RequirementAgent(
        draft_provider=lambda _: (
            called.__setitem__("requirements", True)
            or RequirementDraftSet(
                items=[
                    RequirementDraft(
                        source_kind="acceptance_criterion",
                        source_index=0,
                        source_quote="Results show the selected route",
                        requirement_type="AC",
                    )
                ]
            )
        )
    )
    scenario_agent = TestGenerationAgent(
        draft_provider=lambda _: (
            called.__setitem__("scenarios", True)
            or ScenarioDraftSet(
                scenarios=[
                    ScenarioDraft(
                        requirement_id="KEY-123-AC-001",
                        kind="Functional",
                        title="Verify route results",
                        rationale="Derived from the acceptance criterion.",
                    )
                ]
            )
        )
    )
    case_agent = TestCaseAgent(
        draft_provider=lambda _: (
            called.__setitem__("cases", True)
            or CaseDraftSet(
                cases=[
                    CaseDraft(
                        scenario_id="KEY-123-TS-FUNC-001",
                        steps=[
                            StepDraft(
                                action="Search the supplied route",
                                expected_observation="Results show the selected route",
                            )
                        ],
                    )
                ]
            )
        )
    )
    graph = TestOpsGraph()
    graph.requirement_agent = requirement_agent
    graph.scenario_agent = scenario_agent
    graph.case_agent = case_agent

    result = graph.invoke(
        {
            "run_id": "RUN-20260101-000001",
            "selected_stories": ["KEY-123"],
            "story_summary": "Flight search",
            "acceptance_criteria": ["Results show the selected route"],
            "test_data": {"KEY-123-AC-001": {"route": "BOM-DEL"}},
            "use_openai": True,
        }
    )

    assert called == {"requirements": True, "scenarios": True, "cases": True}
    assert result["cases"][0]["status"] == "Ready"


def _key5_requirements():
    return RequirementAgent().run(
        "KEY-5",
        "Verify departure and return-date validation for round-trip search",
        (
            "Requirement ID: REQ005\n"
            "User Story ID: US005\n"
            "As a round-trip flight-search user,\n"
            "I want the application to enforce valid departure and return-date rules,\n"
            "so that an invalid date sequence cannot be submitted."
        ),
        [
            "The user can select Round Trip.",
            "The user can select a valid departure date.",
            "A return date before the departure date is disabled or rejected.",
            "An invalid date combination does not produce valid flight results.",
            "A validation message is checked when applicable.",
            "Same-day departure and return are tested separately.",
            "Same-day return is not automatically treated as invalid.",
            "Date-validation evidence is captured.",
            "The observed behavior is recorded in logs and reports.",
        ],
    )


def test_agent_1_normalizes_key5_metadata_duties_and_counts():
    result = _key5_requirements()
    descriptions = [item.description for item in result.requirements]

    assert len(result.requirements) == 6
    assert result.counts == {"FR": 0, "NFR": 0, "AC": 6, "BR": 0, "DEP": 0}
    assert all("Requirement ID:" not in text and "User Story ID:" not in text for text in descriptions)
    assert result.source_metadata
    assert {item.text for item in result.source_metadata} == {
        "Requirement Id: REQ005",
        "User Story Id: US005",
    }
    assert result.source_sections.as_a == "round-trip flight-search user,"
    assert result.source_sections.i_want.startswith("the application to enforce")
    assert not any(
        item.requirement_type == "FR" and "I want" in item.description
        for item in result.requirements
    )
    assert all("evidence" not in item.description.casefold() for item in result.requirements)
    assert all("logs and reports" not in item.description.casefold() for item in result.requirements)
    assert {
        item.classification for item in result.technical_requirements
    } == {"TEST_EVIDENCE_REQUIREMENT", "REPORTING_REQUIREMENT"}
    assert len(result.ambiguities) == 3
    assert any("validation message" in item.text.casefold() for item in result.ambiguities)
    assert any("same-day return" in item.text.casefold() for item in result.ambiguities)
    assert any("departure-date window" in item.text.casefold() for item in result.ambiguities)
    assert sum(result.counts.values()) == len(result.requirements)


def test_agent_1_keeps_mixed_search_outcome_as_acceptance_criterion():
    result = RequirementAgent().run(
        "KEY-7",
        "Validate a public one-way flight search",
        acceptance_criteria=[
            "AC-01: With the supplied route/date, record whether a one-way search "
            "yields usable flight cards, a valid no-flights state, or an observable "
            "search error."
        ],
    )

    search_requirement = next(
        item
        for item in result.requirements
        if item.requirement_type == "AC"
    )
    assert search_requirement.id == "KEY-7-AC-001"
    assert "one-way search yields" in search_requirement.description
    assert not any(
        "one-way search yields" in item.text
        for item in result.technical_requirements
    )


def test_agent_1_deduplicates_normalized_ac_and_preserves_lineage():
    result = RequirementAgent().run(
        "KEY-9",
        "Route selection",
        acceptance_criteria=[
            "The user can select a route.",
            "User can select a route",
        ],
    )

    assert len([item for item in result.requirements if item.requirement_type == "AC"]) == 1
    deduplicated = [
        item for item in result.requirements if item.requirement_type == "AC"
    ]
    assert len(deduplicated[0].source_lineage) == 2
    assert result.counts["AC"] == 1


def test_agent_2_clusters_key5_scenarios_by_behavior_and_kind():
    requirements = _key5_requirements()
    scenarios = TestGenerationAgent().run(
        "KEY-5",
        requirements.requirements,
        ambiguities=requirements.ambiguities,
    )

    main = [item for item in scenarios if item.requirement_ids]
    assert len(main) == 3
    assert {item.kind for item in main} == {"Functional", "Negative", "Boundary"}
    assert sum(item.kind == "Functional" for item in main) == 1
    assert sum(item.kind == "Negative" for item in main) == 1
    assert sum(item.kind == "Boundary" for item in main) == 1
    assert any(len(item.requirement_ids) > 1 for item in main)
    assert not any(
        "evidence" in item.description.casefold() or "logs and reports" in item.description.casefold()
        for item in scenarios
    )
    assert all(item.expected_behavior != item.description for item in main)
    assert all(item.preconditions for item in main)
    assert all(item.status == "Ready" for item in main)
    assert any(item.ambiguity_ids for item in main)
    assert not any("validation message" in item.name.casefold() for item in scenarios)
    assert not any(item.code == "duplicate_or_envelope_scenario" for item in [])


def test_agent_3_key5_cases_use_approved_feature_data_and_resolve_statuses():
    requirements = _key5_requirements()
    scenarios = TestGenerationAgent().run(
        "KEY-5",
        requirements.requirements,
        ambiguities=requirements.ambiguities,
    )
    cases = TestCaseAgent().run("KEY-5", scenarios)

    assert all(case.status != "Blocked" for case in cases)
    assert sum(case.status == "Ready" for case in cases) == 3
    assert sum(case.status == "Needs clarification" for case in cases) == 0
    assert all(case.steps for case in cases if case.status == "Ready")
    assert all(case.test_data_strategy for case in cases)
    assert all(case.test_data_strategy.source == "FEATURE_EXAMPLES" for case in cases)
    assert all(
        case.automation_classification == "Automatable"
        for case in cases
        if case.scenario_id != "KEY-5-TS-BND-001"
    )
    boundary = next(case for case in cases if case.scenario_id == "KEY-5-TS-BND-001")
    assert boundary.status == "Ready"
    assert "Do not treat equality alone as invalid" in boundary.expected_result
    assert any("Capture the observed state" in step.action for step in boundary.steps)
    valid = next(case for case in cases if case.scenario_id == "KEY-5-TS-FUNC-001")
    assert {field.name for field in valid.test_data_strategy.fields} >= {
        "tripType",
        "sourceCode",
        "destinationCode",
        "departureDate",
        "returnDate",
        "returnOffset",
    }
    assert any(
        field.source == "GENERATED_RELATIVE_DATE"
        and field.rule == "executionDate + departureOffset"
        for field in valid.test_data_strategy.fields
    )
    assert "calendar date" in valid.test_data_strategy.prohibited_hardcoding


def test_agent_3_resolves_statuses_from_behavior_data_and_safety():
    cases = [
        {
            "has_testable_requirement": True,
            "has_observable_expected_result": True,
            "has_supported_data_strategy": True,
            "has_blocking_ambiguity": False,
            "violates_safety_boundary": False,
            "depends_on_live_inventory": False,
            "expected": ("Ready", "Automatable"),
        },
        {
            "has_testable_requirement": True,
            "has_observable_expected_result": True,
            "has_supported_data_strategy": False,
            "has_blocking_ambiguity": False,
            "violates_safety_boundary": False,
            "depends_on_live_inventory": False,
            "expected": ("Needs clarification", "Blocked"),
        },
        {
            "has_testable_requirement": True,
            "has_observable_expected_result": False,
            "has_supported_data_strategy": True,
            "has_blocking_ambiguity": False,
            "violates_safety_boundary": False,
            "depends_on_live_inventory": False,
            "expected": ("Needs clarification", "Blocked"),
        },
        {
            "has_testable_requirement": True,
            "has_observable_expected_result": True,
            "has_supported_data_strategy": True,
            "has_blocking_ambiguity": False,
            "violates_safety_boundary": False,
            "depends_on_live_inventory": True,
            "expected": ("Ready", "Live-Inventory Dependent"),
        },
        {
            "has_testable_requirement": True,
            "has_observable_expected_result": True,
            "has_supported_data_strategy": True,
            "has_blocking_ambiguity": False,
            "violates_safety_boundary": True,
            "depends_on_live_inventory": False,
            "expected": ("Needs clarification", "Blocked"),
        },
    ]

    for data in cases:
        expected = data.pop("expected")
        status, automation, warnings = determine_case_design_status(**data)
        assert (status, automation) == expected
        if expected[1] == "Live-Inventory Dependent":
            assert warnings and "SKIPPED_NO_INVENTORY" in warnings[0]


def test_agent_3_live_inventory_is_a_warning_not_a_blocker():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="Displayed flight availability is read from current live inventory.",
        source="Acceptance criterion 1",
    )
    scenario = TestGenerationAgent().run("KEY-123", [requirement])[0]
    case = TestCaseAgent().run("KEY-123", [scenario])[0]

    assert case.status == "Ready"
    assert case.automation_classification == "Live-Inventory Dependent"
    assert case.automation_candidate
    assert "SKIPPED_NO_INVENTORY" in case.warnings[0]


def test_agent_3_missing_expected_result_needs_clarification_not_literal_data_block():
    requirement = Requirement(
        id="KEY-123-AC-001",
        requirement_type="AC",
        description="A return date is accepted according to the agreed rule.",
        source="Acceptance criterion 1",
        status="Needs clarification",
        clarification="The accepted return-date rule is unspecified.",
    )
    scenario = TestGenerationAgent().run("KEY-123", [requirement])[0]
    case = TestCaseAgent().run("KEY-123", [scenario])[0]

    assert case.status == "Needs clarification"
    assert case.automation_classification == "Blocked"
    assert case.test_data_strategy.source == "FEATURE_EXAMPLES"
