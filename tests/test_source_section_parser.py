import pytest

from agent_platform.agents.requirement_agent import RequirementAgent
from agent_platform.agents.test_case_agent import TestCaseAgent
from agent_platform.agents.test_generation_agent import TestGenerationAgent
from agent_platform.models import TestStep
from agent_platform.services.source_section_parser import parse_source_sections
from agent_platform.services.story_test_data_contract import (
    KEY1_REQUIRED_FIELDS,
    resolve_story_test_data_contract,
)


_KEY1_SOURCE = """USER STORY:
As a traveler,
I want to search one-way flights and compare fares,
So that I can choose a flight before booking.

BUSINESS OBJECTIVE:
Help travelers find suitable flights.

DESCRIPTION:
Search using the selected source and destination airports.

ACCEPTANCE CRITERIA:
AC1: The user can select One Way.
AC2: The source autocomplete suggestion matching sourceCode is selected.
AC3: The destination autocomplete suggestion matching destinationCode is selected.
AC4: Committed source and destination fields contain the expected airport codes.
AC5: Search reaches flights available, no flights available, or result error.
AC6: The route summary matches the selected source and destination codes.
AC7: Traveller counts and travel class match selected inputs.
AC8: A displayed flight can be selected dynamically.
AC9: Details of the selected flight are captured.
AC10: At least one fare is present when fares are available.
AC11: Retrieved fare names are nonblank.
AC12: Displayed fare prices are positive.
AC13: LOWEST_PRICE selects the minimum positive parsed fare.
AC14: FIRST_AVAILABLE selects the first eligible displayed fare.
AC15: Book Now belongs to the selected fare card.
AC16: The login popup appears after selecting Book Now.
AC17: Required login controls are visible.
AC18: Screenshot evidence is captured for search and fare outcomes.
AC19: No flights or no fares produce the unavailable inventory state.
AC20: Test outcomes are recorded in logs and reports.

BUSINESS RULES:
BR1: Source and destination cannot be the same.
BR2: Airport autocomplete selection must match the requested airport code.
BR3: Search results preserve the selected route.
BR4: Displayed fare names must not be blank.
BR5: Fare prices must be positive.
BR6: LOWEST_PRICE selects the minimum eligible fare.
BR7: FIRST_AVAILABLE selects the first eligible fare.
BR8: Book Now opens the login popup without completing a booking.

TECHNICAL EVIDENCE REQUIREMENTS:
- Capture screenshots for relevant outcomes.

REPORTING REQUIREMENTS:
- Record execution outcomes in logs and reports.
"""


@pytest.mark.parametrize("story_id", [f"KEY-{number}" for number in range(1, 7)])
def test_source_section_parser_extracts_numbered_sections_for_key1_through_key6(story_id):
    source = _KEY1_SOURCE.replace("one-way", "round-trip") if story_id == "KEY-5" else _KEY1_SOURCE
    sections = parse_source_sections("IRCTC flight search", source)

    assert [item.source_number for item in sections.acceptance_criteria] == list(range(1, 21))
    assert [item.source_number for item in sections.business_rules] == list(range(1, 9))
    assert sections.as_a == "traveler,"
    assert sections.i_want.startswith("to search")
    assert sections.so_that.startswith("I can choose")
    assert sections.business_objective
    assert sections.description


def test_source_section_parser_extracts_numbered_business_rules_embedded_in_story_text():
    sections = parse_source_sections(
        "Flight search",
        "USER STORY\n"
        "As a traveller,\n"
        "I want to search flights,\n"
        "so that I can view current options.\n"
        "BR1. Source and destination must be different.\n"
        "BR2. Live fare values are dynamic.",
    )

    assert [item.source_number for item in sections.business_rules] == [1, 2]
    assert [item.text for item in sections.business_rules] == [
        "Source and destination must be different.",
        "Live fare values are dynamic.",
    ]
    assert sections.so_that == "I can view current options."


def test_source_section_parser_extracts_jira_test_data_instead_of_substituting_feature_values():
    sections = parse_source_sections(
        "Flight search",
        "USER STORY\nAs a traveller,\nI want to search flights,\n"
        "so that I can view current options.\n"
        "TEST DATA\nTrip Type: One Way\nSource City: Mumbai\n"
        "Source Airport Code: BOM\nDestination City: New Delhi\n"
        "Destination Airport Code: DEL\nDeparture Offset: 3 days\n"
        "Adults: 1\nChildren: 0\nInfants: 0\nTravel Class: Economy\n"
        "Fare Strategy: LOWEST_PRICE\n",
    )
    contract = resolve_story_test_data_contract(
        "KEY-1", sections, "Search one-way flights", allow_feature_examples=False
    )
    assert contract.source == "JIRA"
    assert contract.example_rows == [{
        "tripType": "One Way",
        "sourceCity": "Mumbai",
        "sourceCode": "BOM",
        "destinationCity": "New Delhi",
        "destinationCode": "DEL",
        "departureOffset": "3 days",
        "adults": "1",
        "children": "0",
        "infants": "0",
        "travelClass": "Economy",
        "fareStrategy": "LOWEST_PRICE",
    }]


def test_source_ambiguity_heading_is_not_a_business_rule_and_observation_policy_is_traced():
    description = (
        "USER STORY\n"
        "As a traveller,\n"
        "I want to select traveller counts,\n"
        "so that the search uses the selected party.\n"
        "ACCEPTANCE CRITERIA\n"
        "AC1. Unsupported count combinations are prevented or rejected by the application.\n"
        "BUSINESS RULES\n"
        "BR1. At least one adult is required for a normal public search unless the application explicitly supports another rule.\n"
        "BR2. The automation must not invent unsupported maximum counts; observed application limits must be reported if Jira does not state numeric limits.\n"
        "AMBIGUITY TO RETAIN IF NOT DEFINED ELSEWHERE\n"
        "The exact supported minimum/maximum adults, children, and infants, and any infant-to-adult ratio, "
        "must be treated as application-observed constraints unless separately specified in Jira.\n"
    )
    heading = "AMBIGUITY TO RETAIN IF NOT DEFINED ELSEWHERE"
    sections = parse_source_sections("Traveller counts", description)
    assert [rule.source_number for rule in sections.business_rules] == [1, 2]
    assert len(sections.ambiguities) == 1
    assert "application-observed constraints" in sections.ambiguities[0].text

    result = RequirementAgent().run(
        "KEY-3", "Traveller counts", description,
        business_rules=[heading, sections.ambiguities[0].text],
    )
    assert len(result.ambiguities) == 1
    assert all(heading not in item.description for item in result.requirements)
    assert len([item for item in result.requirements if item.requirement_type == "BR"]) == 2
    scenarios = TestGenerationAgent().run(
        "KEY-3", result.requirements, ambiguities=result.ambiguities
    )
    constraint = next(item for item in scenarios if "traveller-count constraints" in item.name)
    assert constraint.status == "Ready"
    assert constraint.ambiguity_ids == [result.ambiguities[0].id]
    assert "observed supported limits" in constraint.expected_behavior
    assert "without inventing numeric constraints" in constraint.expected_behavior
    assert all(item.status == "Ready" for item in scenarios)
    cases = TestCaseAgent().run("KEY-3", scenarios, source_sections=result.source_sections)
    assert all(case.status == "Ready" for case in cases)
    constraint_case = next(case for case in cases if case.scenario_id == constraint.id)
    assert len(constraint_case.steps) == 3
    assert "observe" in constraint_case.steps[0].action
    assert "inconclusive" in constraint_case.steps[-1].expected_observation


def test_unresolved_source_ambiguity_remains_a_clarification():
    description = (
        "ACCEPTANCE CRITERIA\n"
        "AC1. Unsupported count combinations are prevented or rejected by the application.\n"
        "AMBIGUITY TO RETAIN IF NOT DEFINED ELSEWHERE\n"
        "The required maximum number of infants is not defined.\n"
    )
    result = RequirementAgent().run("KEY-3", "Traveller counts", description)
    scenarios = TestGenerationAgent().run(
        "KEY-3", result.requirements, ambiguities=result.ambiguities
    )
    ambiguity_scenario = next(item for item in scenarios if item.ambiguity_ids)
    assert ambiguity_scenario.status == "Needs clarification"
    assert "maximum number of infants" in ambiguity_scenario.clarification


def test_key1_requirements_are_section_aware_testable_and_keep_source_numbers():
    result = RequirementAgent().run(
        "KEY-1",
        "IRCTC Air one-way flight search",
        _KEY1_SOURCE,
    )
    requirements = result.requirements
    product_acs = [item for item in requirements if item.requirement_type == "AC"]
    business_rules = [item for item in requirements if item.requirement_type == "BR"]

    assert len(result.source_sections.acceptance_criteria) == 20
    assert [item.source_number for item in result.source_sections.business_rules] == list(range(1, 9))
    assert all(item.source_number not in {18, 20} for item in product_acs)
    assert [item.source_number for item in product_acs] == list(range(1, 18)) + [19]
    assert [item.source_number for item in business_rules] == list(range(1, 9))
    assert not any(
        item.description.upper() in {"BUSINESS OBJECTIVE", "DESCRIPTION", "ACCEPTANCE CRITERIA"}
        for item in requirements
    )
    assert not any(item.requirement_type == "FR" for item in requirements)
    assert all(item.status == "Ready" for item in product_acs)
    assert {item.classification for item in result.technical_requirements} >= {
        "TEST_EVIDENCE_REQUIREMENT",
        "REPORTING_REQUIREMENT",
    }


def test_key1_scenario_clusters_are_atomic_and_free_of_return_date_contamination():
    requirements = RequirementAgent().run(
        "KEY-1",
        "IRCTC Air one-way flight search",
        _KEY1_SOURCE,
    )
    scenarios = TestGenerationAgent().run("KEY-1", requirements.requirements)

    assert 6 <= len(scenarios) <= 8
    assert not any("return date" in scenario.name.casefold() for scenario in scenarios)
    assert not any(
        "Round Trip" in precondition
        for scenario in scenarios
        for precondition in scenario.preconditions
    )
    search = next(s for s in scenarios if "one-way flight search" in s.name.casefold())
    fare_validation = next(s for s in scenarios if "fare cards" in s.name.casefold())
    fare_strategy = next(s for s in scenarios if "lowest_price" in s.name.casefold())
    first_strategy = next(s for s in scenarios if "first_available" in s.name.casefold())
    assert fare_validation.kind == "Functional"
    assert fare_strategy.kind == "Functional"
    assert first_strategy.kind == "Functional"
    assert all(s.status == "Ready" for s in scenarios if s.requirement_ids)
    assert {
        "KEY-1-AC-002",
        "KEY-1-AC-003",
        "KEY-1-AC-004",
        "KEY-1-AC-005",
    } <= set(search.requirement_ids)
    assert "autocomplete suggestions match" in search.expected_behavior


def test_key1_agent3_uses_only_one_way_fields_and_relevant_runtime_values():
    requirements = RequirementAgent().run(
        "KEY-1",
        "IRCTC Air one-way flight search",
        _KEY1_SOURCE,
    )
    scenarios = TestGenerationAgent().run("KEY-1", requirements.requirements)
    cases = TestCaseAgent().run(
        "KEY-1",
        scenarios,
        source_sections=requirements.source_sections,
    )
    one_way_contract = resolve_story_test_data_contract(
        "KEY-1",
        requirements.source_sections,
        "Submit a valid one-way flight search",
    )

    assert one_way_contract.scenario_outline == "Search one-way flights using verified database search data"
    assert one_way_contract.fields == KEY1_REQUIRED_FIELDS
    assert all(case.status == "Ready" for case in cases)
    for case in cases:
        fields = {field.name for field in case.test_data_strategy.fields}
        assert not {"returnOffset", "invalidReturnOffset", "returnDate"} & fields
        assert not {"displayedFlights", "displayedFares"} & fields
        if any(
            phrase in case.title.casefold()
            for phrase in ("retrieve and validate fare cards", "apply lowest_price", "apply first_available")
        ):
            assert "fareCards" in fields
        if "no flights or no fares" in case.title.casefold():
            assert "inventoryState" in fields
        if "login" in case.title.casefold():
            assert {"selectedFareCard", "bookNowControl"} <= fields


def test_key1_combined_fare_policy_produces_ready_atomic_one_way_scenarios():
    source = """SUMMARY
Verify one-way flight search and dynamic fare selection.
USER STORY
As an IRCTC Air user,
I want to select a fare dynamically,
so that I can review current fare options.
ACCEPTANCE CRITERIA
AC1. A one-way flight search can be submitted using valid route and future departure data.
AC2. The results area reaches flights available, no flights available, or result error.
AC3. A displayed flight is selected dynamically.
AC4. Every retrieved fare has a nonblank name and a parsed positive price.
AC5. The configured fare strategy supports LOWEST_PRICE and FIRST_AVAILABLE.
AC6. For LOWEST_PRICE, the selected fare has the minimum positive parsed price.
AC7. Book Now on the selected fare card opens the login popup with required controls visible.
AC8. A valid future departure date can be selected using the approved relative-date strategy.
BUSINESS RULES
BR1. Source and destination must be different airports.
BR2. Live airline, flight, fare, price, result count, and card order are dynamic values.
BR3. The login popup is the final public-journey boundary.
BR4. Live-inventory absence must not be recorded as a fabricated pass.
"""
    requirements = RequirementAgent().run(
        "KEY-1",
        "Verify one-way flight search and dynamic fare selection",
        source,
    )
    scenarios = TestGenerationAgent().run("KEY-1", requirements.requirements)
    cases = TestCaseAgent().run(
        "KEY-1",
        scenarios,
        source_sections=requirements.source_sections,
    )

    assert [item.source_number for item in requirements.source_sections.acceptance_criteria] == list(
        range(1, 9)
    )
    assert [item.source_number for item in requirements.source_sections.business_rules] == list(
        range(1, 5)
    )
    assert all(item.status == "Ready" for item in requirements.requirements)
    assert all(item.status == "Ready" for item in scenarios)
    assert all(item.status == "Ready" for item in cases)
    assert {item.name for item in scenarios} >= {
        "Submit a valid one-way flight search",
        "Select a displayed flight dynamically and capture its details",
        "Retrieve and validate displayed fare cards",
        "Apply the LOWEST_PRICE fare strategy",
        "Apply the FIRST_AVAILABLE fare strategy",
        "Open the login popup from the selected fare card and stop",
        "Record unavailable flights or fares honestly",
    }
    assert not any(
        item.kind == "Boundary"
        for item in scenarios
        if "retrieve and validate" in item.name.casefold()
        or "fare strategy" in item.name.casefold()
    )
    assert all(
        not {"returnOffset", "invalidReturnOffset", "returnDate"}
        & {field.name for field in case.test_data_strategy.fields}
        for case in cases
    )
    assert all(
        step.action.strip() and step.expected_observation.strip()
        for case in cases
        if case.status == "Ready"
        for step in case.steps
    )


def test_test_step_serialization_and_template_use_the_nonempty_step_fields():
    step = TestStep(
        step_number=1,
        action="Select the One Way trip type.",
        expected_observation="One Way is shown as selected.",
    )

    serialized = step.model_dump()
    assert serialized == {
        "step_number": 1,
        "action": "Select the One Way trip type.",
        "expected_observation": "One Way is shown as selected.",
    }
    assert all(value for value in serialized.values())
    template = (
        __import__("pathlib")
        .Path(__file__)
        .parents[1]
        .joinpath("ui", "templates", "test_cases.html")
        .read_text(encoding="utf-8")
    )
    assert "{{ step.step_number }}." in template
    assert "{{ step.action }}" in template
    assert "{{ step.expected_observation }}" in template
