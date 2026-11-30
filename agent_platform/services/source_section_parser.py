from __future__ import annotations

import re
from collections.abc import Iterable

from agent_platform.guardrails.content_sanitization import sanitize_free_text
from agent_platform.models import NumberedSourceText, SourceSections

_HEADINGS = {
    "SUMMARY": "summary",
    "USER STORY": "user_story",
    "BUSINESS OBJECTIVE": "business_objective",
    "DESCRIPTION": "description",
    "SCOPE": "description",
    "ACCEPTANCE CRITERIA": "acceptance_criteria",
    "ACCEPTANCE CRITERION": "acceptance_criteria",
    "BUSINESS RULES": "business_rules",
    "BUSINESS RULE": "business_rules",
    "AMBIGUITY TO RETAIN IF NOT DEFINED ELSEWHERE": "ambiguities",
    "TEST-DATA CONTRACT": "test_data_contract",
    "TEST DATA CONTRACT": "test_data_contract",
    "TEST DATA": "test_data_contract",
    "TECHNICAL EVIDENCE REQUIREMENTS": "technical_evidence_requirements",
    "AUTOMATION REQUIREMENTS": "automation_requirements",
    "REPORTING REQUIREMENTS": "reporting_requirements",
    "OUT OF SCOPE": "out_of_scope",
    "LABELS": "labels",
    "PRIORITY": "priority",
    "DEPENDENCIES": "dependencies",
}
_LIST_SECTIONS = {
    "test_data_contract",
    "technical_evidence_requirements",
    "automation_requirements",
    "reporting_requirements",
    "out_of_scope",
    "labels",
    "dependencies",
}


_HEADING_PATTERN = "|".join(re.escape(value) for value in sorted(_HEADINGS, key=len, reverse=True))
_INLINE_HEADING = re.compile(
    rf"(?:^|(?<=[.!?])\s+)(?P<heading>{_HEADING_PATTERN})(?=$|\s|:)", re.I,
)
_NUMBERED_BOUNDARY = re.compile(r"(?:^|(?<=[.!?;])\s+)(?=(?:AC|BR)\s*-?\s*\d+\s*[:.)-])", re.I)


def source_section_lines(description: str) -> list[tuple[int, str]]:
    """Recover explicit paragraph boundaries while retaining physical line provenance."""
    output: list[tuple[int, str]] = []
    for number, raw in enumerate(description.splitlines(), start=1):
        headings = []
        for match in _INLINE_HEADING.finditer(raw):
            tail = raw[match.end():].lstrip()
            # Unpunctuated prose such as 'Business rules must...' is not a heading.
            if not tail or tail.startswith(":") or tail[0].isupper() or match.group("heading").upper() in {"TEST DATA", "TEST DATA CONTRACT", "TEST-DATA CONTRACT"}:
                headings.append(match)
        numbered = bool(re.search(r"\b(?:AC|BR)\s*-?\s*\d+\s*[:.)-]", raw, re.I))
        compound = len(headings) > 1 and numbered
        starts_heading = bool(headings and headings[0].start("heading") == len(raw) - len(raw.lstrip()))
        explicit_inline = starts_heading and (
            raw[headings[0].end():].lstrip().startswith(":")
            or re.match(r"\s*(?:(?:AC|BR)\s*-?\s*\d+\s*[:.)-]|As\s+an?\s)", raw[headings[0].end():], re.I)
        )
        fragments = []
        if compound or explicit_inline:
            position = 0
            for match in headings:
                if raw[position:match.start("heading")].strip():
                    fragments.append(raw[position:match.start("heading")].strip())
                fragments.append(match.group("heading"))
                position = match.end()
                if raw[position:position + 1] == ":":
                    position += 1
            if raw[position:].strip():
                fragments.append(raw[position:].strip())
        else:
            fragments = [raw]
        for fragment in fragments:
            # Numbered requirements are split only when the fragment itself is labelled.
            if re.match(r"^\s*(?:AC|BR)\s*-?\s*\d+\s*[:.)-]", fragment, re.I):
                parts = _NUMBERED_BOUNDARY.split(fragment)
            else:
                parts = [fragment]
            for part in parts:
                if part.strip():
                    output.append((number, part.strip()))
    return output


def parse_source_sections(
    summary: str,
    description: str,
    acceptance_criteria: Iterable[str] = (),
    business_rules: Iterable[str] = (),
    dependencies: Iterable[str] = (),
) -> SourceSections:
    parsed: dict[str, object] = {
        "summary": sanitize_free_text(summary),
        "acceptance_criteria": [],
        "business_rules": [],
        "ambiguities": [],
        "test_data_contract": [],
        "technical_evidence_requirements": [],
        "automation_requirements": [],
        "reporting_requirements": [],
        "out_of_scope": [],
        "labels": [],
        "priority": "",
        "dependencies": [],
    }
    narrative: dict[str, list[str]] = {
        "user_story": [],
        "business_objective": [],
        "description": [],
    }
    section: str | None = None
    story_fields = {"as_a": [], "i_want": [], "so_that": []}

    for line_number, raw_line in source_section_lines(description):
        line = sanitize_free_text(raw_line).strip()
        if not line:
            continue
        if re.match(r"^(?:Requirement\s+ID|User\s+Story\s+ID)\s*:", line, re.I):
            continue
        heading_text = re.sub(r"^\s*(?:[-*]\s+)", "", line).rstrip(":").strip().upper()
        heading = _HEADINGS.get(heading_text)
        if heading:
            section = heading
            continue
        if section == "ambiguities":
            parsed["ambiguities"].append(
                NumberedSourceText(
                    text=line,
                    source_lineage=[f"description[{line_number - 1}]"],
                )
            )
            continue
        if re.match(r"^BR\s*-?\s*\d+\s*[:.)-]\s*", line, re.I) and section not in _LIST_SECTIONS:
            _append_numbered(parsed["business_rules"], line, "business_rules", line_number)
            continue
        if re.match(r"^AC\s*-?\s*\d+\s*[:.)-]\s*", line, re.I) and section in {None, "description", "acceptance_criteria"}:
            _append_numbered(parsed["acceptance_criteria"], line, "acceptance_criteria", line_number)
            continue
        story_match = re.match(r"^(As\s+an?\s+|I\s+want\s+|So\s+that\s+)(.*)$", line, re.I)
        if section == "user_story" or (section is None and story_match):
            if story_match:
                prefix = story_match.group(1).casefold()
                key = "as_a" if prefix.startswith("as") else "i_want" if prefix.startswith("i") else "so_that"
                story_fields[key].append(story_match.group(2).strip())
            elif story_fields["i_want"] and not story_fields["so_that"]:
                story_fields["i_want"].append(line)
            elif story_fields["so_that"]:
                story_fields["so_that"].append(line)
            else:
                narrative["user_story"].append(line)
            continue
        if section in {"acceptance_criteria", "business_rules"}:
            _append_numbered(parsed[section], line, section, line_number)
            continue
        if section == "priority":
            parsed["priority"] = _join_text([str(parsed["priority"]), line])
            continue
        if section in _LIST_SECTIONS:
            _append_list(parsed[section], line)
            continue
        if section in narrative:
            narrative[section].append(line)
        elif not section:
            narrative["description"].append(line)

    has_sectioned_criteria = bool(parsed["acceptance_criteria"])
    if not has_sectioned_criteria:
        for index, value in enumerate(acceptance_criteria):
            line = sanitize_free_text(value).strip()
            if not line or line.rstrip(":").upper() in _HEADINGS:
                continue
            _append_numbered(
                parsed["acceptance_criteria"],
                line,
                "acceptance_criteria",
                index + 1,
            )
    for index, value in enumerate(business_rules):
        line = sanitize_free_text(value).strip()
        ambiguity_texts = {item.text.casefold() for item in parsed["ambiguities"]}
        if line and line.rstrip(":").upper() not in _HEADINGS and line.casefold() not in ambiguity_texts:
            _append_numbered(
                parsed["business_rules"],
                line,
                "business_rules",
                index + 1,
            )
    for value in dependencies:
        line = sanitize_free_text(value).strip()
        if line:
            _append_list(parsed["dependencies"], line)

    parsed["acceptance_criteria"] = _dedupe_numbered(parsed["acceptance_criteria"])
    parsed["business_rules"] = _dedupe_numbered(parsed["business_rules"])
    parsed["as_a"] = _join_text(story_fields["as_a"])
    parsed["i_want"] = _join_text(story_fields["i_want"])
    parsed["so_that"] = _join_text(story_fields["so_that"])
    parsed["business_objective"] = _join_text(narrative["business_objective"])
    parsed["description"] = _join_text(narrative["description"])
    return SourceSections.model_validate(parsed)


def _append_numbered(
    target: list[NumberedSourceText],
    raw_text: str,
    section: str,
    line_number: int,
) -> None:
    text = re.sub(r"^\s*(?:[-*]\s+)", "", raw_text).strip()
    prefix = r"(?:AC\s*-?\s*)?" if section == "acceptance_criteria" else r"(?:BR\s*-?\s*)?"
    match = re.match(rf"^{prefix}(\d+)\s*[:.)-]\s*(.+)$", text, re.I)
    if match:
        target.append(
            NumberedSourceText(
                source_number=int(match.group(1)),
                text=match.group(2).strip(),
                source_lineage=[f"{section}[{line_number - 1}]"],
            )
        )
    else:
        target.append(
            NumberedSourceText(
                source_number=len(target) + 1,
                text=text,
                source_lineage=[f"{section}[{line_number - 1}]"],
            )
        )


def _append_list(target: list[str], raw_text: str) -> None:
    text = re.sub(r"^\s*(?:[-*]\s+|\d+[.)]\s*)", "", raw_text).strip()
    if text:
        target.append(text)


def _dedupe_numbered(items: list[NumberedSourceText]) -> list[NumberedSourceText]:
    unique: list[NumberedSourceText] = []
    by_text: dict[str, NumberedSourceText] = {}
    for item in items:
        key = re.sub(r"\W+", " ", item.text.casefold()).strip()
        existing = by_text.get(key)
        if existing:
            existing.source_lineage.extend(
                value for value in item.source_lineage if value not in existing.source_lineage
            )
            continue
        by_text[key] = item
        unique.append(item)
    return unique


def _join_text(values: list[str]) -> str:
    return " ".join(value.strip() for value in values if value.strip()).strip()
