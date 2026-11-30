import json

import pytest

from run_local_demo import run_replay
from tests.test_source_section_parser import _KEY1_SOURCE


_KEY5_SOURCE = {
    "key": "KEY-5",
    "summary": "Verify departure and return-date validation for round-trip search",
    "description": (
        "Requirement ID: REQ005\n"
        "User Story ID: US005\n"
        "As a round-trip flight-search user,\n"
        "I want the application to enforce valid departure and return-date rules,\n"
        "so that an invalid date sequence cannot be submitted."
    ),
    "acceptance_criteria": [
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
}

_STORY_INPUTS = [
    pytest.param(
        "KEY-1",
        "IRCTC Air flight search and validation",
        _KEY1_SOURCE,
        [],
        id="KEY-1-captured-no-acceptance-criteria",
    ),
    pytest.param(
        "KEY-2",
        "Verify round-trip flight search with multiple travellers",
        (
            "Requirement ID: REQ002\n"
            "User Story ID: US002\n"
            "As a flight-search user,\n"
            "I want to search for a round-trip flight with multiple travellers,\n"
            "so that I can verify onward and return travel options through the login stage."
        ),
        [
            "The user can select Round Trip.",
            "The user can select different source and destination airports.",
            "The user can select a valid departure date.",
            "The user can select a return date after the departure date.",
            "The user can configure one adult and one child.",
            "The selected travel class is applied.",
            "The Results page shows the correct route, dates, travellers, and class.",
            "An onward flight can be selected.",
            "A return flight can be selected when the application requires separate selection.",
            "Dynamic fare options are displayed.",
            "An available fare can be selected.",
            "Book Now opens the login popup.",
        ],
        id="KEY-2-captured-offline-issue",
    ),
    pytest.param(
        "KEY-3",
        "Reject a return date before the departure date",
        "",
        ["A return date before the departure date is rejected."],
        id="KEY-3-synthetic-offline-policy-regression",
    ),
    pytest.param(
        "KEY-4",
        "Search results meet the stated response-time target",
        "",
        ["Search response time is within 2 seconds."],
        id="KEY-4-synthetic-offline-policy-regression",
    ),
    pytest.param(
        "KEY-5",
        _KEY5_SOURCE["summary"],
        _KEY5_SOURCE["description"],
        _KEY5_SOURCE["acceptance_criteria"],
        id="KEY-5-observed-issue-fixture",
    ),
    pytest.param(
        "KEY-6",
        "Use the airport catalogue to populate airport choices",
        "",
        ["Airport choices returned by the named airport catalogue integration are displayed."],
        id="KEY-6-synthetic-offline-policy-regression",
    ),
]


@pytest.mark.parametrize(
    ("story_id", "summary", "description", "acceptance_criteria"),
    _STORY_INPUTS,
)
def test_offline_replay_regression_for_key1_through_key6(
    story_id,
    summary,
    description,
    acceptance_criteria,
    tmp_path,
):
    result = run_replay(
        story_id,
        f"RUN-20261117-{int(story_id[-1]):02d}0101",
        tmp_path,
        story_summary=summary,
        story_description=description,
        acceptance_criteria=acceptance_criteria,
        use_openai=False,
        source_issue=_KEY5_SOURCE if story_id == "KEY-5" else None,
    )
    run_path = tmp_path / result["artifacts"]["run"]
    rtm_path = tmp_path / result["artifacts"]["rtm"]
    run = json.loads(run_path.read_text(encoding="utf-8"))
    rtm = json.loads(rtm_path.read_text(encoding="utf-8"))

    assert run["story_id"] == story_id
    assert run["mode"] == "replay"
    assert run["execution"]["status"] == "PASSED"
    assert run["execution"]["execution_mode"] == "REPLAY_BROWSER_MOCK"
    assert run["automation"]["status"] == "plan_only"
    assert sum(run["requirement_counts"].values()) == len(run["requirements"])
    assert all(
        case["steps"] and case["test_data_strategy"]
        for case in run["cases"]
        if case["status"] == "Ready"
    )
    assert all(
        requirement["id"] in {
            linked_id
            for scenario in run["scenarios"]
            for linked_id in scenario["requirement_ids"]
        }
        for requirement in run["requirements"]
    )
    assert rtm["summary"]["metrics"]["mapping_coverage"]["denominator"] == len(
        run["requirements"]
    )

    if story_id == "KEY-1":
        assert [item["source_number"] for item in run["source_sections"]["acceptance_criteria"]] == list(
            range(1, 21)
        )
        assert [item["source_number"] for item in run["source_sections"]["business_rules"]] == list(
            range(1, 9)
        )
        assert not any(
            "business objective" in item["description"].casefold()
            or "description:" in item["description"].casefold()
            for item in run["requirements"]
        )
        assert 6 <= len(run["scenarios"]) <= 8
        assert not any("return date" in item["name"].casefold() for item in run["scenarios"])
        assert not any(
            "Round Trip" in precondition
            for item in run["scenarios"]
            for precondition in item["preconditions"]
        )
        assert all(case["status"] == "Ready" for case in run["cases"])
        assert all(
            not {"returnOffset", "invalidReturnOffset", "returnDate"}
            & {field["name"] for field in case["test_data_strategy"]["fields"]}
            for case in run["cases"]
        )
    elif story_id == "KEY-3":
        assert any(scenario["kind"] == "Negative" for scenario in run["scenarios"])
    elif story_id == "KEY-4":
        assert any(scenario["kind"] == "Non-functional" for scenario in run["scenarios"])
        assert any(
            case["status"] == "Ready"
            and any("Measure the stated quality target" in step["action"] for step in case["steps"])
            for case in run["cases"]
        )
    elif story_id == "KEY-5":
        assert {scenario["kind"] for scenario in run["scenarios"]} == {
            "Functional",
            "Negative",
            "Boundary",
        }
        assert {case["status"] for case in run["cases"]} == {"Ready"}
    elif story_id == "KEY-6":
        assert any(scenario["kind"] == "Integration" for scenario in run["scenarios"])
