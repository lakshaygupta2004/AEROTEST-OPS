from __future__ import annotations

import re
from datetime import date, datetime, timedelta
from typing import Any


_IATA_CODE = re.compile(r"^[A-Z]{3}$")
_SEARCH_ACTION = re.compile(r"\b(?:search|find|query)\b", re.IGNORECASE)
_RESULT_OUTCOME = re.compile(
    r"\b(?:results?|available|availability|no flights?|itinerary|flights?)\b",
    re.IGNORECASE,
)


def validate_live_search_route(
    origin: str,
    destination: str,
    departure_date: str,
    *,
    today: date | None = None,
) -> dict[str, str]:
    """Validate public-search inputs without allowing booking or passenger data."""
    origin_code = origin.strip().upper()
    destination_code = destination.strip().upper()
    if not _IATA_CODE.fullmatch(origin_code):
        raise ValueError("Origin must be a three-letter IATA airport code.")
    if not _IATA_CODE.fullmatch(destination_code):
        raise ValueError("Destination must be a three-letter IATA airport code.")
    if origin_code == destination_code:
        raise ValueError("Origin and destination must be different airports.")
    try:
        departure = datetime.strptime(departure_date.strip(), "%Y-%m-%d").date()
    except (AttributeError, ValueError) as error:
        raise ValueError("Departure date must use YYYY-MM-DD format.") from error
    current_date = today or date.today()
    if departure <= current_date:
        raise ValueError("Departure date must be in the future.")
    if departure > current_date + timedelta(days=365):
        raise ValueError("Departure date must be within the next 365 days.")
    return {
        "origin": origin_code,
        "destination": destination_code,
        "departure_date": departure.isoformat(),
    }


def validate_live_search_case(
    requirement: dict[str, Any],
    scenario: dict[str, Any],
    case: dict[str, Any],
) -> None:
    """Require a Ready Agent 1–3 trace that describes a flight search and result."""
    requirement_id = requirement.get("id")
    scenario_id = scenario.get("id")
    if requirement.get("status", "Ready") != "Ready":
        raise ValueError("The selected flight-search requirement must be Ready.")
    if scenario.get("status", "Ready") != "Ready":
        raise ValueError("The selected flight-search scenario must be Ready.")
    if case.get("status") != "Ready":
        raise ValueError("The selected flight-search test case must be Ready.")
    if case.get("automation_candidate") is not True:
        raise ValueError("The selected flight-search test case is not an automation candidate.")
    if case.get("scenario_id") != scenario_id:
        raise ValueError("The selected test case does not link to its supplied scenario.")
    linked_requirements = set(case.get("requirement_ids") or [])
    if not requirement_id or requirement_id not in linked_requirements:
        raise ValueError("The selected test case does not link to its supplied requirement.")
    if requirement_id not in set(scenario.get("requirement_ids") or []):
        raise ValueError("The selected scenario does not link to its supplied requirement.")
    if not str(case.get("objective") or "").strip() or not str(
        case.get("expected_result") or ""
    ).strip():
        raise ValueError("The selected test case needs an objective and expected result.")

    steps = case.get("steps") or []
    actions = " ".join(str(step.get("action") or "") for step in steps)
    expected = " ".join(
        str(step.get("expected_observation") or "") for step in steps
    )
    if not steps or not _SEARCH_ACTION.search(actions):
        raise ValueError("The selected test case must include a flight-search action.")
    result_text = " ".join((str(case.get("expected_result") or ""), expected))
    if not _RESULT_OUTCOME.search(result_text):
        raise ValueError("The selected test case must assert an observable search result.")
