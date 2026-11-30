"""Deterministic, RTM-constrained test-case selection."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any


_SUITES = {
    "P0", "P1", "P2", "P3", "P4", "SMOKE", "SANITY", "REGRESSION",
    "DEFECT_RETEST", "SELECTED", "ALL", "CUSTOM",
}
_TAG_SUITES = {"SMOKE", "SANITY", "REGRESSION"}
_TAG_TOKEN = re.compile(r"\s*(\(|\)|@[A-Za-z0-9_.:-]+|and\b|or\b|not\b)", re.IGNORECASE)
_PRIORITY = re.compile(r"^P[0-4]$")


def select_test_cases(
    test_cases: Iterable[Any],
    rtm: Mapping[str, Any],
    suite: str,
    *,
    test_case_ids: Iterable[str] | None = None,
    requirement_ids: Iterable[str] | None = None,
    defect_ids: Iterable[str] | None = None,
    dependency_ids: Iterable[str] | None = None,
    priorities: Iterable[str] | str | None = None,
    tag_expression: str | None = None,
) -> dict[str, Any]:
    """Select existing, RTM-linked cases for a suite or explicit selection.

    Explicit case/requirement IDs constrain suite selections. Dependencies are
    additive but are included only when they are known cases linked by the RTM.
    ``SELECTED`` requires case IDs, requirement IDs, or both.
    """
    suite_name, suite_priorities = _normalize_suite(suite)
    requested_priorities = _normalize_priorities(priorities)
    priority_filter = (
        suite_priorities & requested_priorities
        if suite_priorities and requested_priorities
        else suite_priorities or requested_priorities
    )
    tag_ast = _parse_tag_expression(tag_expression) if tag_expression is not None else None

    cases = [_as_mapping(case) for case in test_cases]
    case_by_id: dict[str, Mapping[str, Any]] = {}
    for case in cases:
        case_id = case.get("id")
        if not isinstance(case_id, str) or not case_id.strip():
            raise ValueError("Every test-case record must have a non-empty string 'id'.")
        case_id = case_id.strip()
        if case_id in case_by_id:
            raise ValueError(f"Duplicate test-case ID: {case_id}")
        case_by_id[case_id] = case

    rows = rtm.get("rows") if isinstance(rtm, Mapping) else None
    if not isinstance(rows, list):
        raise ValueError("RTM must contain a 'rows' list.")
    case_requirements: dict[str, set[str]] = {case_id: set() for case_id in case_by_id}
    known_requirements: set[str] = set()
    rtm_case_ids: set[str] = set()
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        requirement_id = row.get("requirement_id")
        if isinstance(requirement_id, str) and requirement_id.strip():
            requirement_id = requirement_id.strip()
            known_requirements.add(requirement_id)
            for case_id in _identifiers(row.get("test_case_ids")):
                if case_id in case_by_id:
                    case_requirements[case_id].add(requirement_id)
                    rtm_case_ids.add(case_id)

    requested_cases = _identifiers(test_case_ids)
    requested_requirements = _identifiers(requirement_ids)
    requested_defects = _identifiers(defect_ids)
    requested_dependencies = _identifiers(dependency_ids)
    defect_case_map = _defect_case_map(rtm)
    known_defects = set(defect_case_map)
    unknown = {
        "test-case": requested_cases - set(case_by_id),
        "requirement": requested_requirements - known_requirements,
        "defect": requested_defects - known_defects,
        "dependency": requested_dependencies - set(case_by_id),
    }
    unknown = {kind: sorted(ids) for kind, ids in unknown.items() if ids}
    if unknown:
        details = "; ".join(
            f"unknown {kind} ID(s): {', '.join(ids)}" for kind, ids in unknown.items()
        )
        raise ValueError(details)
    unmapped_cases = (requested_cases | requested_dependencies) - rtm_case_ids
    if unmapped_cases:
        raise ValueError(
            f"Test-case ID(s) are not linked by any RTM row: {', '.join(sorted(unmapped_cases))}."
        )
    unmapped_requirements = {
        requirement_id
        for requirement_id in requested_requirements
        if not any(requirement_id in linked for linked in case_requirements.values())
    }
    if unmapped_requirements:
        raise ValueError(
            "Requirement ID(s) have no existing RTM-linked test cases: "
            f"{', '.join(sorted(unmapped_requirements))}."
        )
    if suite_name == "DEFECT_RETEST" and not requested_defects:
        raise ValueError("DEFECT_RETEST requires at least one explicit defect_id.")
    if suite_name == "SELECTED" and not (requested_cases or requested_requirements):
        raise ValueError("SELECTED requires explicit test_case_ids and/or requirement_ids.")
    if suite_name == "CUSTOM" and not (
        requested_cases or requested_requirements or requested_defects
        or priority_filter or tag_ast is not None
    ):
        raise ValueError(
            "CUSTOM requires at least one explicit case, requirement, defect, priority, or tag-expression filter."
        )

    allowed_cases = requested_cases if requested_cases else set(case_by_id)
    if requested_requirements:
        cases_for_requirements = {
            case_id
            for case_id, linked_requirements in case_requirements.items()
            if linked_requirements & requested_requirements
        }
        allowed_cases &= cases_for_requirements

    defect_case_ids = {
        case_id
        for defect_id in requested_defects
        for case_id in defect_case_map.get(defect_id, set())
        if case_id in case_by_id
    }
    selected_reasons: dict[str, str] = {}
    excluded_reasons: dict[str, tuple[str, str]] = {}

    def exclude(case_id: str, code: str, message: str) -> None:
        excluded_reasons.setdefault(case_id, (code, message))

    for case_id, case in case_by_id.items():
        if case_id not in rtm_case_ids:
            exclude(case_id, "NOT_IN_RTM", "Case is not linked by any RTM row.")
            continue
        if case_id not in allowed_cases:
            if requested_cases or requested_requirements:
                exclude(case_id, "OUTSIDE_EXPLICIT_SELECTION", "Case is outside the requested case/requirement IDs.")
                continue
        if suite_priorities:
            matches = str(case.get("priority", "")).strip().upper() in suite_priorities
            reason_code = "PRIORITY_NOT_MATCHED"
        elif suite_name in _TAG_SUITES:
            tags = _explicit_suite_tags(case)
            matches = suite_name in tags
            reason_code = "SUITE_TAG_NOT_MATCHED" if tags else "NO_EXPLICIT_SUITE_TAGS"
        elif suite_name == "DEFECT_RETEST":
            matches = case_id in defect_case_ids
            reason_code = "DEFECT_NOT_MAPPED"
        elif suite_name == "CUSTOM":
            matches = True
            reason_code = "CUSTOM_FILTER_NOT_MATCHED"
        elif suite_name == "ALL":
            matches = True
            reason_code = "OUTSIDE_EXPLICIT_SELECTION"
        else:
            matches = suite_name == "SELECTED" and case_id in allowed_cases
            reason_code = "OUTSIDE_EXPLICIT_SELECTION"

        if matches and requested_priorities and not suite_priorities:
            if str(case.get("priority", "")).strip().upper() not in requested_priorities:
                matches = False
                reason_code = "PRIORITY_NOT_MATCHED"
        elif matches and requested_priorities and suite_priorities:
            if str(case.get("priority", "")).strip().upper() not in requested_priorities:
                matches = False
                reason_code = "PRIORITY_NOT_MATCHED"

        if matches and requested_defects and suite_name != "DEFECT_RETEST":
            if case_id not in defect_case_ids:
                matches = False
                reason_code = "DEFECT_NOT_MAPPED"

        if matches and tag_ast is not None:
            if not _evaluate_tag_expression(tag_ast, _explicit_suite_tags(case)):
                matches = False
                reason_code = "TAG_EXPRESSION_NOT_MATCHED"

        if matches:
            is_explicit = (
                suite_name == "SELECTED"
                or case_id in requested_cases
                or bool(case_requirements[case_id] & requested_requirements)
            )
            selected_reasons[case_id] = "EXPLICIT_SELECTION" if is_explicit else "SUITE_MATCH"
        else:
            exclude(case_id, reason_code, _excluded_message(reason_code, suite_name))

    for case_id in requested_dependencies:
        selected_reasons[case_id] = "DEPENDENCY_REGRESSION"
        excluded_reasons.pop(case_id, None)

    selected_ids = sorted(selected_reasons)
    excluded_ids = [
        {
            "test_case_id": case_id,
            "reason_code": excluded_reasons[case_id][0],
            "reason": excluded_reasons[case_id][1],
        }
        for case_id in sorted(excluded_reasons)
    ]
    no_match_reason = None
    if not selected_ids:
        no_match_reason = _no_match_reason(
            suite_name, cases, rtm_case_ids, defect_case_ids, allowed_cases
        )

    return {
        "suite": suite_name,
        "priorities": sorted(priority_filter, key=lambda value: int(value[1:])) if priority_filter else [],
        "tag_expression": tag_expression,
        "selected_ids": selected_ids,
        "selection_reasons": [
            {"test_case_id": case_id, "reason_code": selected_reasons[case_id]}
            for case_id in selected_ids
        ],
        "excluded_ids": excluded_ids,
        "no_match_reason": no_match_reason,
    }


def _as_mapping(record: Any) -> Mapping[str, Any]:
    if isinstance(record, Mapping):
        return record
    model_dump = getattr(record, "model_dump", None)
    if callable(model_dump):
        value = model_dump()
        if isinstance(value, Mapping):
            return value
    legacy_dump = getattr(record, "dict", None)
    if callable(legacy_dump):
        value = legacy_dump()
        if isinstance(value, Mapping):
            return value
    raise ValueError("Test-case records must be mappings or validated models.")


def _identifiers(values: Any) -> set[str]:
    if values is None:
        return set()
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, Iterable) or isinstance(values, Mapping):
        raise ValueError("Explicit identifiers must be a string or an iterable of strings.")
    cleaned = []
    for value in values:
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Explicit identifiers must contain only non-empty strings.")
        cleaned.append(value.strip())
    if len(cleaned) != len(set(cleaned)):
        raise ValueError("Explicit identifiers must not contain duplicates.")
    return set(cleaned)


def _normalize_suite(suite: str) -> tuple[str, set[str]]:
    suite_name = str(suite).strip().upper()
    if suite_name in _SUITES:
        return suite_name, {suite_name} if _PRIORITY.fullmatch(suite_name) else set()
    pieces = suite_name.split("+")
    if len(pieces) > 1 and all(_PRIORITY.fullmatch(piece) for piece in pieces):
        if len(pieces) != len(set(pieces)):
            raise ValueError(f"Priority suite {suite!r} contains a duplicate priority.")
        ordered = sorted(pieces, key=lambda value: int(value[1:]))
        return "+".join(ordered), set(ordered)
    raise ValueError(
        f"Unknown suite {suite!r}; expected one of {', '.join(sorted(_SUITES))} "
        "or a P0-P4 combination such as P1+P2."
    )


def _normalize_priorities(priorities: Iterable[str] | str | None) -> set[str]:
    if priorities is None:
        return set()
    if isinstance(priorities, str):
        values = priorities.split("+")
    elif isinstance(priorities, Iterable) and not isinstance(priorities, Mapping):
        values = list(priorities)
    else:
        raise ValueError("Priorities must be a string or an iterable of P0-P4 strings.")
    normalized = []
    for value in values:
        if not isinstance(value, str) or not _PRIORITY.fullmatch(value.strip().upper()):
            raise ValueError("Priority filters must contain only P0, P1, P2, P3, or P4.")
        normalized.append(value.strip().upper())
    if len(normalized) != len(set(normalized)):
        raise ValueError("Priority filters must not contain duplicates.")
    return set(normalized)


def _parse_tag_expression(expression: str) -> Any:
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("A tag expression must be a non-empty string.")
    tokens = []
    position = 0
    while position < len(expression):
        match = _TAG_TOKEN.match(expression, position)
        if match is None:
            if expression[position:].strip() == "":
                break
            raise ValueError(f"Unsupported tag-expression syntax near {expression[position:]!r}.")
        tokens.append(match.group(1))
        position = match.end()

    cursor = 0

    def parse_primary() -> Any:
        nonlocal cursor
        if cursor >= len(tokens):
            raise ValueError("Incomplete tag expression.")
        token = tokens[cursor]
        if token.lower() == "not":
            cursor += 1
            return ("not", parse_primary())
        if token == "(":
            cursor += 1
            value = parse_or()
            if cursor >= len(tokens) or tokens[cursor] != ")":
                raise ValueError("Unbalanced parentheses in tag expression.")
            cursor += 1
            return value
        if token.startswith("@"):
            cursor += 1
            return ("tag", token[1:].casefold())
        raise ValueError(f"Unsupported tag-expression syntax near {token!r}.")

    def parse_and() -> Any:
        nonlocal cursor
        value = parse_primary()
        while cursor < len(tokens) and tokens[cursor].lower() == "and":
            cursor += 1
            value = ("and", value, parse_primary())
        return value

    def parse_or() -> Any:
        nonlocal cursor
        value = parse_and()
        while cursor < len(tokens) and tokens[cursor].lower() == "or":
            cursor += 1
            value = ("or", value, parse_and())
        return value

    result = parse_or()
    if cursor != len(tokens):
        raise ValueError(f"Unsupported tag-expression syntax near {tokens[cursor]!r}.")
    return result


def _evaluate_tag_expression(expression: Any, tags: set[str]) -> bool:
    operation = expression[0]
    if operation == "tag":
        return expression[1] in {tag.lstrip("@").casefold() for tag in tags}
    if operation == "not":
        return not _evaluate_tag_expression(expression[1], tags)
    if operation == "and":
        return _evaluate_tag_expression(expression[1], tags) and _evaluate_tag_expression(expression[2], tags)
    return _evaluate_tag_expression(expression[1], tags) or _evaluate_tag_expression(expression[2], tags)


def _explicit_suite_tags(case: Mapping[str, Any]) -> set[str]:
    tags: set[str] = set()
    for field in ("suite_tags", "groups", "tags"):
        value = case.get(field)
        if isinstance(value, str):
            values = value.split(",")
        elif isinstance(value, Iterable) and not isinstance(value, Mapping):
            values = value
        else:
            continue
        tags.update(
            str(item).strip().lstrip("@").upper()
            for item in values
            if isinstance(item, str) and item.strip()
        )
    return tags


def _defect_case_map(rtm: Mapping[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}

    def add(defect_id: Any, case_ids: Any) -> None:
        if isinstance(defect_id, str) and defect_id.strip():
            result.setdefault(defect_id.strip(), set()).update(_identifiers(case_ids))

    rows = rtm.get("rows", [])
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        row_case_ids = row.get("test_case_ids")
        for key in ("defect_id", "defect_ids"):
            for defect_id in _identifiers(row.get(key)):
                add(defect_id, row_case_ids)
        defects = row.get("defects")
        if isinstance(defects, Mapping):
            for defect_id in defects:
                add(defect_id, row_case_ids)
        elif isinstance(defects, Iterable) and not isinstance(defects, str):
            for defect in defects:
                if isinstance(defect, Mapping):
                    add(defect.get("defect_id", defect.get("id")), row_case_ids)
                else:
                    add(defect, row_case_ids)

    for field in ("defect_mappings", "defects"):
        mappings = rtm.get(field)
        if isinstance(mappings, Mapping):
            for defect_id, mapping in mappings.items():
                if isinstance(mapping, Mapping):
                    case_ids = _mapping_case_ids(mapping)
                else:
                    case_ids = mapping
                add(defect_id, case_ids)
        elif isinstance(mappings, Iterable) and not isinstance(mappings, str):
            for mapping in mappings:
                if isinstance(mapping, Mapping):
                    add(
                        mapping.get("defect_id", mapping.get("id")),
                        _mapping_case_ids(mapping),
                    )
    return result


def _mapping_case_ids(mapping: Mapping[str, Any]) -> Any:
    case_ids = mapping.get("test_case_ids", mapping.get("case_ids"))
    if case_ids is not None:
        return case_ids
    case_id = mapping.get("test_case_id", mapping.get("case_id"))
    return [case_id] if isinstance(case_id, str) else None


def _excluded_message(reason_code: str, suite: str) -> str:
    if reason_code == "NO_EXPLICIT_SUITE_TAGS":
        return (
            f"Case has no explicit suite_tags, groups, or tags value for {suite}; "
            "add an explicit suite tag to select it."
        )
    if reason_code == "SUITE_TAG_NOT_MATCHED":
        return f"Case has explicit tags but none match the requested {suite} suite."
    if reason_code == "PRIORITY_NOT_MATCHED":
        return f"Case priority does not match {suite}."
    if reason_code == "DEFECT_NOT_MAPPED":
        return "Case is not explicitly mapped to any requested defect ID."
    return "Case is outside the requested selection."


def _no_match_reason(
    suite: str,
    cases: list[Mapping[str, Any]],
    rtm_case_ids: set[str],
    defect_case_ids: set[str],
    allowed_cases: set[str],
) -> str:
    if suite in _TAG_SUITES:
        has_tags = any(_explicit_suite_tags(case) for case in cases)
        if not has_tags:
            return (
                f"No cases have explicit suite_tags, groups, or tags for {suite}; "
                "add the requested suite tag to eligible test cases."
            )
        return f"No RTM-linked cases match the explicit {suite} suite tag and requested constraints."
    if suite == "DEFECT_RETEST":
        return "No existing RTM-linked cases are explicitly mapped to the requested defect IDs."
    if suite == "SELECTED":
        return "No requested case or requirement IDs resolve to RTM-linked existing cases."
    if suite == "CUSTOM":
        return "No RTM-linked cases match the explicit custom filters."
    if suite == "ALL":
        return "No RTM-linked cases satisfy the requested explicit constraints."
    if "+" in suite or _PRIORITY.fullmatch(suite):
        return f"No RTM-linked cases match the requested priorities {suite}."
    if not (rtm_case_ids & allowed_cases):
        return "No requested cases are linked by the RTM."
    return f"No RTM-linked cases match suite {suite}."
