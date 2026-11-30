"""Parse explicit KEY-1/KEY-3 examples without changing Jira source content."""
from __future__ import annotations

import re
from typing import Any


CABIN = r"(?:Premium Economy|Business|Economy)"
COUNTS = r"(?P<adults>\d+)\s+adults?,\s*(?P<children>\d+)\s+child(?:ren)?,\s*(?P<infants>\d+)\s+infants?"


def oneway_source_datasets(run: dict[str, Any]) -> list[dict[str, Any]]:
    story = run.get("story_id")
    if story not in {"KEY-1", "KEY-3"}:
        return []
    source = run.get("source_issue") or {}
    raw = str(source.get("raw_description") or source.get("description") or "")
    prefix = "one_way_" if story == "KEY-1" else "traveller_mix_"
    declarations = list(re.finditer(rf"\b(?P<name>{prefix}[A-Za-z0-9_]+)\s*:\s*(?P<body>[^.\n]+)\.", raw))
    records = []
    for declaration in declarations:
        body = declaration.group("body").strip()
        if story == "KEY-1":
            pattern = (
                r"(?P<origin>[A-Z]{3})\s+to\s+(?P<destination>[A-Z]{3}),\s*departure offset\s*\+?(?P<offsets>\d+)\s+days?,\s*"
                + COUNTS + rf",\s*(?P<class>{CABIN})(?:\s+with\s+(?P<fallback>{CABIN})\s+fallback|,\s*no fallback),\s*(?P<strategy>LOWEST_PRICE|FIRST_AVAILABLE)"
            )
        else:
            pattern = (
                r"One Way,\s*(?P<origin>[A-Z]{3})\s+to\s+(?P<destination>[A-Z]{3}),\s*departure(?: offsets?)?\s*(?P<offsets>\+?\d+(?:,\s*\+?\d+)*)\s+days?(?:\s*\(separate examples\))?;\s*"
                + COUNTS + rf";\s*expected total\s+(?P<total>\d+);\s*(?P<class>{CABIN})(?:,\s*(?P<fallback>{CABIN})\s+fallback|,\s*no fallback)?;\s*(?P<strategy>LOWEST_PRICE|FIRST_AVAILABLE)"
            )
        match = re.fullmatch(pattern, body, re.I)
        if match is None:
            raise ValueError(f"Source dataset {declaration.group('name')} is incomplete or uses an unsupported policy; do not guess its values.")
        values = match.groupdict()
        counts = {key: int(values[key]) for key in ("adults", "children", "infants")}
        if counts["adults"] < 1:
            raise ValueError("Positive one-way examples require a source-specified adult.")
        if values.get("total") and int(values["total"]) != sum(counts.values()):
            raise ValueError("Source traveller expected total differs from the supplied count sum.")
        offsets = [int(item.strip().lstrip("+")) for item in values["offsets"].split(",")]
        if any(offset <= 0 for offset in offsets) or len(set(offsets)) != len(offsets):
            raise ValueError("Source departure examples must be distinct positive day offsets.")
        for offset in offsets:
            name = declaration.group("name")
            example = name + f"__plus_{offset}_days" if len(offsets) > 1 else name
            records.append({
                "example": example, "dataset": name, "source_dataset_text": body,
                "origin_code": values["origin"].upper(), "destination_code": values["destination"].upper(),
                "departure_offset_days": offset, "return_offset_days": None,
                "passengers": counts.copy(), "travel_class": values["class"].title(),
                "fallback_classes": [values["fallback"].title()] if values.get("fallback") else [],
                "fare_strategy": values["strategy"].upper(), "expected_total": sum(counts.values()),
                "fare_strategy_source": "JIRA_DATASET",
            })
    names = [record["example"] for record in records]
    if len(names) != len(set(names)):
        raise ValueError("Named source examples are ambiguous; duplicate dataset identifiers are not permitted.")
    declared_names = re.findall(rf"\b({prefix}[A-Za-z0-9_]+)\s*:", raw)
    if len(declarations) != len(declared_names):
        raise ValueError("A named source dataset has no complete terminated definition.")
    return records
