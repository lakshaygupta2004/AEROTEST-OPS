from datetime import date

import pytest

from agent_platform.services.live_search_input import (
    validate_live_search_case,
    validate_live_search_route,
)


def test_live_search_route_normalizes_codes_and_accepts_future_date():
    assert validate_live_search_route(
        "bom", "del", "2026-11-20", today=date(2026, 11, 19)
    ) == {
        "origin": "BOM",
        "destination": "DEL",
        "departure_date": "2026-11-20",
    }


@pytest.mark.parametrize(
    ("origin", "destination", "departure_date", "message"),
    [
        ("BOM", "BOM", "2026-11-20", "different airports"),
        ("Mumbai", "DEL", "2026-11-20", "IATA"),
        ("BOM", "DEL", "2026/11/20", "YYYY-MM-DD"),
        ("BOM", "DEL", "2026-11-19", "future"),
        ("BOM", "DEL", "2027-11-20", "365 days"),
    ],
)
def test_live_search_route_rejects_invalid_input(
    origin, destination, departure_date, message
):
    with pytest.raises(ValueError, match=message):
        validate_live_search_route(
            origin,
            destination,
            departure_date,
            today=date(2026, 11, 19),
        )


def _search_trace():
    requirement = {"id": "KEY-1-AC-002", "status": "Ready"}
    scenario = {
        "id": "KEY-1-TS-FUNC-002",
        "status": "Ready",
        "requirement_ids": ["KEY-1-AC-002"],
    }
    case = {
        "id": "KEY-1-TC-002",
        "status": "Ready",
        "automation_candidate": True,
        "scenario_id": "KEY-1-TS-FUNC-002",
        "requirement_ids": ["KEY-1-AC-002"],
        "objective": "Search for a one-way flight.",
        "expected_result": "Flight results are displayed for the route.",
        "steps": [{
            "step_number": 1,
            "action": "Search flights using the selected route and date.",
            "expected_observation": "The flight results or no-flight message is shown.",
        }],
    }
    return requirement, scenario, case


def test_live_search_case_requires_a_ready_traceable_search_and_result():
    validate_live_search_case(*_search_trace())


def test_live_search_case_rejects_one_way_control_case():
    requirement, scenario, case = _search_trace()
    case["steps"][0]["action"] = "Select the One-Way control."
    with pytest.raises(ValueError, match="flight-search action"):
        validate_live_search_case(requirement, scenario, case)


def test_live_search_case_rejects_unobservable_search_outcome():
    requirement, scenario, case = _search_trace()
    case["expected_result"] = "The search is completed."
    case["steps"][0]["expected_observation"] = ""
    with pytest.raises(ValueError, match="observable search result"):
        validate_live_search_case(requirement, scenario, case)
