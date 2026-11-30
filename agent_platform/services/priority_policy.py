from __future__ import annotations

import re

from agent_platform.models import Scenario, ScenarioKind


_SAFETY_BOUNDARY = re.compile(
    r"\b(?:do not|must not|never|prohibit(?:ed)?)\b.{0,100}"
    r"\b(?:login|credential|password|passenger|payment|book(?:ing)?|"
    r"cancell?ation|refund)\b"
    r"|\b(?:safety|security|integrity) boundary\b"
    r"|\b(?:security|integrity) failure\b",
    re.IGNORECASE,
)
_IDENTICAL_ROUTE = re.compile(
    r"\b(?:same|identical)\b.{0,50}\b(?:source|origin|departure)\b"
    r".{0,80}\b(?:destination|arrival|airport|city)\b"
    r"|\b(?:source|origin)\b.{0,50}\b(?:destination|arrival)\b"
    r".{0,50}\b(?:same|identical)\b",
    re.IGNORECASE,
)
_INVALID_DATE_ORDER = re.compile(
    r"\b(?:return|arrival)\b.{0,60}\b(?:before|earlier than|precede)\b"
    r".{0,60}\b(?:departure|outbound)\b"
    r"|\b(?:before|earlier than|precede)\b.{0,60}\b(?:departure|outbound)\b"
    r".{0,60}\b(?:return|arrival)\b",
    re.IGNORECASE,
)
_DYNAMIC_FLIGHT_FARE = re.compile(
    r"\b(?:dynamic|selected|available)\b.{0,50}\b(?:flight|fare|itinerary)\b"
    r"|\b(?:flight|fare|itinerary)\b.{0,50}\b(?:dynamic|selected|available)\b"
    r"|\bbook now\b|\blogin popup\b|\blogin boundary\b"
    r"|\bfare\b.{0,80}\b(?:belong|associated|association)\b",
    re.IGNORECASE,
)
_CORE_SEARCH = re.compile(
    r"\b(?:one[\s-]?way|round[\s-]?trip)\b.{0,70}\b(?:search|journey|flight)\b"
    r"|\b(?:search|journey)\b.{0,70}\b(?:one[\s-]?way|round[\s-]?trip)\b"
    r"|\bvalid (?:flight )?search\b|\bsearch results integrity\b"
    r"|\bselected airports?\b.{0,70}\b(?:results?|route)\b"
    r"|\bairport codes?\b.{0,70}\b(?:match|correct|selected|committed)\b"
    r"|\bvalid future departure date\b"
    r"|\breturn date\b.{0,60}\b(?:after|later than)\b.{0,60}\bdeparture\b",
    re.IGNORECASE,
)
_CORE_TRAVELLER_VALIDATION = re.compile(
    r"\b(?:travell?er|adult|child|children|infant)\b.{0,100}"
    r"\b(?:constraint|total|sum|limit|consisten(?:t|cy)|invalid|validat)\w*\b"
    r"|\b(?:constraint|total|sum|limit|consisten(?:t|cy)|invalid|validat)\w*\b"
    r".{0,100}\b(?:travell?er|adult|child|children|infant)\b",
    re.IGNORECASE,
)
_SUPPORTING = re.compile(
    r"\b(?:filter|sorting|sort order|alternate|fallback|additional|variant|"
    r"no[- ]inventory|no flights|no fares|database|persistence|evidence|"
    r"report(?:ing)?|workbook|traceability|rtm|defect review|accessibility|"
    r"browser compatibility|performance|reliability)\b",
    re.IGNORECASE,
)
_LOW_RISK = re.compile(
    r"\b(?:minor|cosmetic|formatting|presentation|documentation|"
    r"noncritical|non-critical|nonblocking|non-blocking|optional browser|"
    r"logging improvement|thresholds? (?:are )?tbd|"
    r"no (?:defined )?thresholds?|tbd)\b",
    re.IGNORECASE,
)


def apply_priority_policy(story_id: str, scenario: Scenario) -> Scenario:
    """Assign explainable risk metadata from the linked scenario's source text."""
    text = " ".join(
        (
            scenario.name,
            scenario.description,
            scenario.expected_behavior,
            scenario.clarification,
        )
    )
    normalized_story = story_id.strip().upper()
    priority, reason = _priority_for(normalized_story, scenario.kind, text)
    primary_type, secondary_types = _testing_types(
        normalized_story, scenario.kind, text
    )
    scenario.priority = priority
    scenario.rationale = reason
    scenario.priority_reason = reason
    scenario.priority_source = "BUSINESS_CRITICALITY_POLICY"
    scenario.primary_testing_type = primary_type
    scenario.secondary_testing_types = secondary_types
    return scenario


def validate_priority_metadata(item: dict[str, object]) -> None:
    priority = item.get("priority")
    if priority not in {"P1", "P2", "P3"}:
        raise ValueError("Priority quality gate rejected a missing or unsupported priority.")
    for field in ("priority_reason", "priority_source", "primary_testing_type"):
        value = item.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Priority quality gate requires {field}.")
    if not isinstance(item.get("secondary_testing_types"), list):
        raise ValueError("Priority quality gate requires secondary_testing_types as a list.")


def _priority_for(
    story_id: str,
    kind: ScenarioKind,
    text: str,
) -> tuple[str, str]:
    if _SAFETY_BOUNDARY.search(text):
        return (
            "P1",
            "Verifies the approved safety boundary and prevents prohibited account or transaction actions.",
        )
    if story_id == "KEY-4" and _IDENTICAL_ROUTE.search(text):
        return (
            "P1",
            "Prevents an identical origin and destination from producing a valid search result.",
        )
    if story_id == "KEY-5" and _INVALID_DATE_ORDER.search(text):
        return (
            "P1",
            "Prevents an invalid return-before-departure date sequence from reaching results.",
        )
    if (
        _DYNAMIC_FLIGHT_FARE.search(text)
        or _INVALID_DATE_ORDER.search(text)
        or _CORE_SEARCH.search(text)
    ):
        return (
            "P1",
            "Covers a critical search or dynamic flight-and-fare journey where failure blocks the core user flow.",
        )
    if story_id == "KEY-3" and _CORE_TRAVELLER_VALIDATION.search(text):
        return (
            "P1",
            "Validates traveller constraints, totals, and selection consistency required for a valid search.",
        )
    if story_id == "KEY-6" and re.search(
        r"\b(?:filter|sorting|sort order)\b", text, re.IGNORECASE
    ) and not re.search(r"\b(?:additional|optional|alternative)\b", text, re.IGNORECASE):
        return (
            "P1",
            "Protects core Results-page filtering and sorting behavior and the integrity of selected results.",
        )
    if _LOW_RISK.search(text) or (
        kind == "Non-functional"
        and re.search(r"\b(?:performance|reliability|compatibility|security)\b", text, re.IGNORECASE)
        and re.search(r"\b(?:tbd|not defined|unspecified|no target)\b", text, re.IGNORECASE)
    ):
        return (
            "P3",
            "Covers a lower-risk quality or presentation concern that does not block the primary journey.",
        )
    if _SUPPORTING.search(text):
        return (
            "P2",
            "Covers important supporting behavior, evidence, or quality attributes without replacing core journey checks.",
        )
    if story_id == "KEY-3" and re.search(
        r"\b(?:travell?er|adult|child|children|infant|cabin class|travel class)\b",
        text,
        re.IGNORECASE,
    ):
        return (
            "P1",
            "Validates traveller and cabin-class consistency required to submit the primary search.",
        )
    return (
        "P2",
        "Covers a source-backed functional behavior with no explicit release-blocking risk signal.",
    )


def _testing_types(
    story_id: str,
    kind: ScenarioKind,
    text: str,
) -> tuple[str, list[str]]:
    primary_by_kind = {
        "Functional": "FUNCTIONAL",
        "Negative": "NEGATIVE",
        "Boundary": "BOUNDARY",
        "Integration": "INTEGRATION",
        "Non-functional": "NON_FUNCTIONAL",
    }
    primary = primary_by_kind[kind]
    normalized = text.casefold()
    secondary: list[str] = []
    if re.search(r"\b(?:screen|page|control|button|popup|visible|display)\b", normalized):
        secondary.append("UI")
    if re.search(r"\b(?:one[\s-]?way|round[\s-]?trip|end[- ]to[- ]end|login popup)\b", normalized):
        secondary.extend(("SMOKE", "END_TO_END"))
    if re.search(r"\b(?:dataset|examples row|multiple travellers|multiple airports|data-driven)\b", normalized):
        secondary.append("DATA_DRIVEN")
    if re.search(r"\b(?:live|dynamic|inventory|flight card|fare card)\b", normalized):
        secondary.append("LIVE_INVENTORY")
    if _SAFETY_BOUNDARY.search(text):
        secondary.append("SAFETY_BOUNDARY")
    if re.search(r"\b(?:security|credentials?|privacy|integrity)\b", normalized):
        secondary.append("SECURITY")
    if re.search(r"\b(?:report|evidence|workbook|rtm|traceability|defect review)\b", normalized):
        secondary.append("REPORTING")
    if re.search(r"\b(?:database|persistence|stored data)\b", normalized):
        secondary.append("DATABASE")
    if re.search(r"\b(?:browser compatibility|browser combination|cross-browser)\b", normalized):
        secondary.append("COMPATIBILITY")
    if re.search(r"\b(?:accessibility|keyboard|screen reader|contrast)\b", normalized):
        secondary.append("ACCESSIBILITY")
    if story_id in {"KEY-6", "KEY-7"} and re.search(
        r"\b(?:report|evidence|workbook|rtm|traceability|defect review)\b",
        normalized,
    ):
        secondary.extend(("WORKFLOW", "INTEGRATION"))
    return primary, list(dict.fromkeys(secondary))
