from __future__ import annotations

from typing import Any


def _cell(value: Any) -> str:
    return str(value or "").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def requirements_markdown(result: dict[str, Any]) -> str:
    rows = [
        "| ID | Type | Status | Source | Description | Clarification |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for requirement in result.get("requirements", []):
        rows.append(
            "| "
            + " | ".join(
                _cell(requirement.get(field))
                for field in ("id", "requirement_type", "status", "source", "description", "clarification")
            )
            + " |"
        )
    clarifications = result.get("clarifications", [])
    output = [f"# Requirements — {result.get('story_id', '')}", "", *rows]
    if clarifications:
        output.extend(["", "## Clarifications", ""])
        output.extend(f"- {_cell(item)}" for item in clarifications)
    return "\n".join(output) + "\n"


def scenarios_markdown(story_id: str, scenarios: list[dict[str, Any]]) -> str:
    rows = [
        "| ID | Kind | Status | Requirement IDs | Name | Expected behavior | Clarification |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for scenario in scenarios:
        rows.append(
            "| "
            + " | ".join(
                [
                    _cell(scenario.get("id")),
                    _cell(scenario.get("kind")),
                    _cell(scenario.get("status")),
                    _cell(", ".join(scenario.get("requirement_ids", []))),
                    _cell(scenario.get("name")),
                    _cell(scenario.get("expected_behavior")),
                    _cell(scenario.get("clarification")),
                ]
            )
            + " |"
        )
    return f"# Test Scenarios — {story_id}\n\n" + "\n".join(rows) + "\n"


def test_cases_markdown(story_id: str, cases: list[dict[str, Any]]) -> str:
    output = [f"# Test Cases — {story_id}", ""]
    if not cases:
        return "\n".join([*output, "No test cases were generated.", ""])
    for case in cases:
        output.extend(
            [
                f"## {case.get('id', '')}: {_cell(case.get('title'))}",
                "",
                f"- Scenario: {_cell(case.get('scenario_id'))}",
                f"- Status: {_cell(case.get('status'))}",
                f"- Testing type: {_cell(case.get('testing_type') or case.get('category') or 'Functional')}",
                f"- Priority: {_cell(case.get('priority'))}",
                f"- Priority reason: {_cell(case.get('priority_reason') or case.get('priority_rationale'))}",
                f"- Priority source: {_cell(case.get('priority_source'))}",
                f"- Primary testing type: {_cell(case.get('primary_testing_type') or case.get('testing_type'))}",
                "- Secondary testing types: "
                + _cell(", ".join(
                    str(item) for item in case.get("secondary_testing_types", [])
                )),
                f"- Automation: {_cell(case.get('automation_classification'))}",
                f"- Objective: {_cell(case.get('objective'))}",
            ]
        )
        if case.get("test_data"):
            output.extend(["- Test data:", "```json"])
            import json

            output.append(json.dumps(case["test_data"], indent=2, ensure_ascii=False))
            output.append("```")
        if case.get("steps"):
            output.extend(["", "| # | Action | Expected observation |", "| --- | --- | --- |"])
            for step in case["steps"]:
                output.append(
                    f"| {step.get('number')} | {_cell(step.get('action'))} | "
                    f"{_cell(step.get('expected_observation'))} |"
                )
        if case.get("clarification"):
            output.extend(["", f"> Clarification required: {_cell(case['clarification'])}"])
        output.append("")
    return "\n".join(output)
