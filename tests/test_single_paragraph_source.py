import socket
import subprocess

import httpx
import pytest

from agent_platform.agents.requirement_agent import RequirementAgent
from agent_platform.agents.test_generation_agent import TestGenerationAgent
from agent_platform.agents.test_case_agent import TestCaseAgent
from agent_platform.services.agent4_live_key6 import _evaluate_story_live_cases, _resolve_live_scope
from agent_platform.services.jira_client import JiraIssueClient
from agent_platform.services.source_section_parser import parse_source_sections, source_section_lines


SUMMARY = "Verify one-way flight search and dynamic fare selection"
STORY = "As a flight-search user, I want to complete a one-way search and dynamically inspect an available flight and fare, so that I can validate the public pre-booking journey without using fixed inventory data."
CRITERIA = [
    "The search form loads, One Way is selected, and the source and destination are different airports.",
    "A valid future departure date is accepted; a one-way search does not require a return date.",
    "Adults, children, and infants can be configured; displayed total equals the sum of selected counts. Validate only the supplied combinations and the application's displayed validation; do not invent undocumented limits.",
    "The preferred travel class is retained. Use a fallback only when it is explicitly listed for that dataset.",
    "Search retains the selected route/date/traveller/class values and yields either matching available flight cards, a valid no-flights state, or an observable search error.",
    "If flight cards exist, select a currently displayed card dynamically (not by fixed index or identity) and capture its visible details.",
    "Fare options belong to the selected flight; each displayed fare has a nonblank name and positive price. Select using the dataset's fare strategy.",
    "Clicking Book Now from a selected available fare opens the login popup; its required controls are visible. Closing it restores Results.",
]
DATA = "one_way_mumbai_1: BOM to DEL, departure offset +3 days, 1 adult, 0 children, 0 infants, Economy, no fallback, LOWEST_PRICE. one_way_chennai_2: MAA to BLR, departure offset +5 days, 2 adults, 1 child, 0 infants, Business with Economy fallback, FIRST_AVAILABLE. one_way_hyd_3: HYD to GOI, departure offset +7 days, 1 adult, 0 children, 0 infants, Economy, no fallback, LOWEST_PRICE. Use offsets from the execution date; never hardcode calendar dates, flight identities, fare names, prices, or card positions."
RULES = "Source and destination must differ. A one-way journey has no return-date requirement."
OUT_OF_SCOPE = "Stop at login-popup verification. Do not enter credentials or passenger data and do not submit booking, payment, cancellation, or refund actions."
AUTOMATION = "Use only current rendered flight/fare data; reacquire elements after page updates. No inventory is not itself a search failure: record the no-flights outcome and do not attempt flight/fare selection. The public search form, route/date/traveller/class checks, available-results/no-results handling, dynamic card/fare validation, and login-popup open/close are automation candidates when their expected observations above are available. Any undocumented validation rule or unavailable live inventory is reported as blocked/not applicable with evidence, not guessed."
LINES = ["User story", STORY, "Scope", "IRCTC Air: Trip type is One Way. Cover the public search, Results, flight/fare selection, and login-popup boundary only.", "Acceptance Criteria",
         *[f"AC-{n:02}: {text}" for n, text in enumerate(CRITERIA, 1)], "Test Data", DATA,
         "Business Rules", RULES, "Out of Scope", OUT_OF_SCOPE, "Automation Requirements", AUTOMATION]
FLAT = " ".join(LINES)
STRUCTURED = "\n".join(LINES)


@pytest.fixture(autouse=True)
def offline_only(monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("Parser validation must not contact external systems or launch a process")
    monkeypatch.setattr(socket.socket, "connect", forbidden)
    monkeypatch.setattr(subprocess, "Popen", forbidden)


def test_flat_story_matches_structured_sections_and_preserves_physical_lineage():
    flat = parse_source_sections(SUMMARY, FLAT)
    structured = parse_source_sections(SUMMARY, STRUCTURED)
    assert [item.text for item in flat.acceptance_criteria] == CRITERIA
    assert [item.source_number for item in flat.acceptance_criteria] == list(range(1, 9))
    assert [item.text for item in flat.business_rules] == [RULES]
    assert flat.test_data_contract == [DATA]
    assert flat.out_of_scope == [OUT_OF_SCOPE]
    assert flat.automation_requirements == [AUTOMATION]
    assert not flat.ambiguities
    assert all(item.source_lineage == ["acceptance_criteria[0]"] for item in flat.acceptance_criteria)
    assert all(item.source_lineage != ["acceptance_criteria[0]"] for item in structured.acceptance_criteria)
    assert [item.text for item in flat.acceptance_criteria] == [item.text for item in structured.acceptance_criteria]
    assert FLAT == " ".join(LINES)


def test_jira_one_adf_paragraph_keeps_raw_source_and_separates_criteria():
    def handler(request):
        assert request.method == "GET"
        if request.url.path.endswith("/field"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"key": "KEY-1", "fields": {
            "summary": SUMMARY, "description": {"type": "doc", "version": 1, "content": [
                {"type": "paragraph", "content": [{"type": "text", "text": FLAT}]}]},
        }})
    issue = JiraIssueClient(base_url="https://jira.example.test", email="user@example.test",
                            api_token="test-token", transport=httpx.MockTransport(handler)).fetch_issue("KEY-1")
    assert issue["raw_description"] == FLAT
    assert issue["acceptance_criteria"] == CRITERIA
    assert issue["business_rules"] == [RULES]
    assert STORY in issue["description"] and DATA in issue["description"]
    assert CRITERIA[0] not in issue["description"]
    assert OUT_OF_SCOPE in issue["description"]


def test_flat_source_produces_same_ready_case_ids_and_offline_live_eligibility():
    generated = []
    for source in (FLAT, STRUCTURED):
        requirements = RequirementAgent().run("KEY-1", SUMMARY, source)
        scenarios = TestGenerationAgent().run("KEY-1", requirements.requirements, ambiguities=requirements.ambiguities)
        cases = TestCaseAgent().run("KEY-1", scenarios, source_sections=requirements.source_sections)
        generated.append([(c.id, c.title, c.status) for c in cases])
        run = {"story_id": "KEY-1", "source_issue": {"raw_description": source},
               "cases": [c.model_dump() for c in cases]}
        eligible = [c for c in _evaluate_story_live_cases(run, _resolve_live_scope(run)) if c["eligible"]]
        assert len(eligible) == 1
        assert eligible[0]["title"] == "Submit a valid one-way flight search"
        assert all(step.action.strip() and step.expected_observation.strip() for c in cases if c.status == "Ready" for step in c.steps)
    assert generated[0] == generated[1]


@pytest.mark.parametrize("text", [
    "The acceptance criteria should mention business rules and test data.",
    "Business rules must be documented. Acceptance criteria are reviewed later.",
    "The message references AC-01: and BR-02: as examples, not requirements.",
    "The search costs 1.50 and supports version 2.0. Do not split ordinary sentences.",
])
def test_unlabelled_prose_is_not_invented_into_sections(text):
    assert source_section_lines(text) == [(1, text)]
    parsed = parse_source_sections("Story", text)
    assert not parsed.acceptance_criteria and not parsed.business_rules


def test_explicit_inline_colons_and_hyphenated_numbering_are_supported():
    parsed = parse_source_sections("Story", "Acceptance Criteria: AC-02: Search works. AC-05: No results is valid. Business Rules: BR-03: Airports differ.")
    assert [c.source_number for c in parsed.acceptance_criteria] == [2, 5]
    assert [c.text for c in parsed.acceptance_criteria] == ["Search works.", "No results is valid."]
    assert parsed.business_rules[0].source_number == 3
    assert parsed.business_rules[0].text == "Airports differ."


def test_multiline_metadata_lists_and_explicit_ambiguity_remain_separate():
    source = "Requirement ID: REQ1\nUser Story ID: US1\nAcceptance Criteria\nAC1: Search works.\nAMBIGUITY TO RETAIN IF NOT DEFINED ELSEWHERE\nMaximum travellers is not specified.\nOut of Scope\nBR-2: Do not execute payment."
    parsed = parse_source_sections("Story", source)
    assert [c.text for c in parsed.acceptance_criteria] == ["Search works."]
    assert parsed.ambiguities[0].text == "Maximum travellers is not specified."
    assert parsed.out_of_scope == ["BR-2: Do not execute payment."]
    assert not parsed.business_rules
