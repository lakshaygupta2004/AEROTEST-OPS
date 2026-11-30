from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from agent_platform.models import SourceSections, StoryTestDataContract

FEATURE_FILE = (
    Path(__file__).resolve().parents[2]
    / "java-automation"
    / "src"
    / "test"
    / "resources"
    / "features"
    / "IRCTCAirBooking.feature"
)

KEY1_REQUIRED_FIELDS = [
    "datasetKey",
    "tripType",
    "sourceCity",
    "sourceCode",
    "destinationCity",
    "destinationCode",
    "departureOffset",
    "adults",
    "children",
    "infants",
    "travelClass",
    "fallbackClasses",
    "fareStrategy",
    "expectedOutcome",
]


def resolve_story_test_data_contract(
    story_id: str,
    sections: SourceSections | None,
    scenario_text: str,
    feature_path: str | Path = FEATURE_FILE,
    *,
    allow_feature_examples: bool = True,
) -> StoryTestDataContract:
    if sections and sections.test_data_contract:
        aliases = {
            "trip type": "tripType",
            "city": "city",
            "airport code": "airportCode",
            "source city": "sourceCity",
            "source airport code": "sourceCode",
            "source code": "sourceCode",
            "destination city": "destinationCity",
            "destination airport code": "destinationCode",
            "destination code": "destinationCode",
            "departure offset": "departureOffset",
            "alternate departure offsets": "departureOffsets",
            "return offset": "returnOffset",
            "invalid return offset": "invalidReturnOffset",
            "same-day offset": "sameDayOffset",
            "adults": "adults",
            "children": "children",
            "infants": "infants",
            "travel class": "travelClass",
            "fallback classes": "fallbackClasses",
            "fare strategy": "fareStrategy",
            "expected outcome": "expectedOutcome",
            "expected validation": "expectedValidation",
            "expected final stage": "expectedFinalStage",
            "airline filter": "airlineFilter",
            "price range": "priceRange",
            "stops filter": "stopsFilter",
            "departure filter": "departureFilter",
            "arrival filter": "arrivalFilter",
            "sort": "sort",
            "database status": "databaseStatus",
        }
        global_row: dict[str, str] = {}
        rows: list[dict[str, str]] = []
        current: dict[str, str] | None = None
        for line in sections.test_data_contract:
            dataset = re.fullmatch(r"\s*Dataset\s+(\d+)\s*:?\s*", line, re.I)
            if dataset:
                if current is not None:
                    rows.append(current)
                current = {**global_row, "datasetKey": f"Jira Dataset {dataset.group(1)}"}
                continue
            label, separator, raw = line.partition(":")
            key = aliases.get(label.strip().casefold())
            value = raw.strip()
            if not separator or not key or not value:
                continue
            target = global_row if key in {
                "tripType", "expectedOutcome", "expectedValidation", "expectedFinalStage",
            } or current is None else current
            if key in target and target[key] != value:
                raise ValueError(f"Jira test-data contract has conflicting values for {label}.")
            target[key] = value
        if current is not None:
            rows.append(current)
        if rows:
            for row in rows:
                row.update(global_row)
        elif global_row:
            rows = [global_row]
        if rows:
            fields = list(dict.fromkeys(key for row in rows for key in row))
            return StoryTestDataContract(
                story_id=story_id,
                scenario_outline="Jira Test Data",
                fields=fields,
                example_rows=rows,
                source="JIRA",
            )

    source_text = " ".join(
        [
            scenario_text,
            sections.summary if sections else "",
            sections.as_a if sections else "",
            sections.i_want if sections else "",
            sections.so_that if sections else "",
            sections.description if sections else "",
            sections.business_objective if sections else "",
        ]
    ).casefold()
    feature_is_named_in_source = bool(
        re.search(r"\b(?:feature examples|scenario outline examples|visible scenario outline)\b", source_text)
    )
    if not allow_feature_examples and not feature_is_named_in_source:
        return StoryTestDataContract(
            story_id=story_id,
            scenario_outline="No source-provided test data",
            source="NEEDS_CLARIFICATION",
        )
    trip_type = (
        "Round Trip"
        if re.search(r"\bround[\s-]?trip\b|\breturn date\b|\bsame[\s-]?day\b", source_text)
        else "One Way"
    )
    outlines = _parse_feature_outlines(Path(feature_path).read_text(encoding="utf-8"))
    candidates = [
        outline
        for outline in outlines
        if (
            any(row.get("tripType", "").casefold() == trip_type.casefold() for row in outline["rows"])
            or (
                trip_type == "Round Trip"
                and "return-date rules" in str(outline["name"]).casefold()
            )
        )
    ]
    if not candidates:
        raise ValueError(f"No {trip_type} test-data Scenario Outline was found in {feature_path}")

    def outline_score(outline: dict[str, object]) -> int:
        name = str(outline["name"]).casefold()
        score = 0
        if re.search(r"\b(same[\s-]?day|invalid return|return date|date validation)\b", source_text):
            score += 20 if "return-date rules" in name else 0
        if re.search(r"\b(fare|book now|login popup)\b", source_text):
            score += 20 if "fare" in name else 0
        if re.search(r"\b(search|submit|route|airport)\b", source_text):
            score += 10 if "search" in name else 0
        return score

    if trip_type == "One Way":
        required = KEY1_REQUIRED_FIELDS
    elif re.search(
        r"\b(same[\s-]?day|invalid return|return date before|date validation)\b",
        source_text,
    ):
        required = [
            "departureOffset",
            "invalidReturnOffset",
            "sameDayOffset",
            "expectedValidation",
        ]
    else:
        required = [
            "datasetKey",
            "tripType",
            "sourceCity",
            "sourceCode",
            "destinationCity",
            "destinationCode",
            "departureOffset",
            "returnOffset",
            "adults",
            "children",
            "infants",
            "travelClass",
            "fallbackClasses",
        ]
    candidates_with_fields = [
        outline
        for outline in candidates
        if all(field in outline["fields"] for field in required)
    ]
    if not candidates_with_fields:
        raise ValueError(f"No {trip_type} Scenario Outline contains required fields: {', '.join(required)}")
    selected = max(candidates_with_fields, key=outline_score)
    missing = [field for field in required if field not in selected["fields"]]
    if missing:
        raise ValueError(
            f"{selected['name']} is missing required test-data fields: {', '.join(missing)}"
        )
    return StoryTestDataContract(
        story_id=story_id,
        scenario_outline=selected["name"],
        fields=selected["fields"],
        example_rows=[
            row
            for row in selected["rows"]
            if not row.get("tripType")
            or row.get("tripType", "").casefold() == trip_type.casefold()
        ],
        source="FEATURE_EXAMPLES",
    )


def _parse_feature_outlines(text: str) -> list[dict[str, object]]:
    outlines: list[dict[str, object]] = []
    current: dict[str, object] | None = None
    in_examples = False
    for line in text.splitlines():
        outline_match = re.match(r"^\s*Scenario Outline:\s*(.+?)\s*$", line, re.I)
        if outline_match:
            if current:
                outlines.append(current)
            current = {"name": outline_match.group(1), "fields": [], "rows": []}
            in_examples = False
            continue
        if current is None:
            continue
        if re.match(r"^\s*Scenario:", line, re.I):
            outlines.append(current)
            current = None
            in_examples = False
            continue
        if re.match(r"^\s*Examples:\s*$", line, re.I):
            in_examples = True
            continue
        if in_examples and re.match(r"^\s*\|.*\|\s*$", line):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            if not current["fields"]:
                current["fields"] = cells
            else:
                values = cells
                fields = current["fields"]
                if len(values) == len(fields):
                    current["rows"].append(dict(zip(fields, values)))
    if current:
        outlines.append(current)
    return outlines
