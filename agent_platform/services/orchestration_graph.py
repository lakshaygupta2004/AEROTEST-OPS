from __future__ import annotations

from typing import Any


AGENT_OUTPUT_KEYS = {
    "agent1": ("requirements", "source_snapshot"),
    "agent2": ("scenarios", "scenarios_markdown"),
    "agent3": ("test_cases", "test_cases_markdown"),
    "agent4": (
        "agent4_plan",
        "agent4_plan_zip",
        "agent4_executable_zip",
        "agent4_live_plan_zip",
        "agent4_live_executable_zip",
        "agent4_handoff",
        "agent4_live_handoff",
        "agent4_live_locator_validation",
        "live_case_selection",
    ),
    "agent5": (
        "pytest_html",
        "junit_xml",
        "automation_log",
        "console_output",
        "execution_summary",
        "evidence_manifest",
        "agent5_execution_report",
    ),
    "agent6": (
        "agent6_execution_report",
        "agent6_rtm",
        "rtm",
        "rtm_excel",
        "agent_workbook",
        "executive_summary",
    ),
}

AGENT_LABELS = {
    "agent1": "Agent 1 · Requirements",
    "agent2": "Agent 2 · Scenarios",
    "agent3": "Agent 3 · Test cases",
    "agent4": "Agent 4 · Automation",
    "agent5": "Agent 5 · Execution",
    "agent6": "Agent 6 · Reporting",
}


def build_orchestration_graph(run: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    automation = run.get("automation") or {}
    execution = run.get("execution") or {}
    report = run.get("report") or {}
    artifacts = run.get("artifacts") or {}
    classifications = run.get("agent_evidence_classification") or {}
    mode = str(run.get("mode") or "").upper()
    default_classification = "REPLAY" if "REPLAY" in mode else "NOT_RECORDED"

    stages = {
        "agent1": (
            "COMPLETED" if run.get("requirements") else "NOT_STARTED",
            "Requirements are present." if run.get("requirements") else "No requirements are stored.",
        ),
        "agent2": (
            "COMPLETED" if run.get("scenarios") else "NOT_STARTED",
            "Scenarios are present." if run.get("scenarios") else "No scenarios are stored.",
        ),
        "agent3": (
            "COMPLETED" if run.get("cases") else "NOT_STARTED",
            "Test cases are present." if run.get("cases") else "No test cases are stored.",
        ),
        "agent4": (
            str(
                automation.get("locator_status")
                or automation.get("live_locator_validation_status")
                or automation.get("planning_status")
                or automation.get("package_status")
                or "NOT_STARTED"
            ),
            "; ".join(
                f"{label}: {automation[key]}"
                for key, label in (
                    ("planning_status", "Planning"),
                    ("live_locator_validation_status", "Live validation"),
                    ("quality_gate_status", "Quality gate"),
                    ("package_status", "Package"),
                    ("agent5_handoff_status", "Agent 5 handoff"),
                )
                if automation.get(key)
            ) or "No Agent 4 state is recorded.",
        ),
        "agent5": (
            str(
                "NOT_EXECUTED"
                if automation.get("agent5_handoff_status") == "NOT_EXECUTED"
                else execution.get("status") or "NOT_STARTED"
            ),
            str(
                automation.get("agent5_handoff_status")
                or execution.get("execution_mode")
                or "No Agent 5 handoff is recorded."
            ),
        ),
        "agent6": (
            str(report.get("status") or "NOT_STARTED"),
            str(
                report.get("summary")
                or "No Agent 6 report status is recorded."
            ),
        ),
    }

    nodes = []
    for index, (agent, label) in enumerate(AGENT_LABELS.items(), start=1):
        status, detail = stages[agent]
        nodes.append({
            "agent": agent,
            "label": label,
            "order": index,
            "status": status,
            "evidence_classification": str(
                classifications.get(agent) or default_classification
            ),
            "detail": detail,
            "depends_on": AGENT_LABELS.get(f"agent{index - 1}", ""),
            "outputs": [
                key for key in AGENT_OUTPUT_KEYS[agent]
                if isinstance(artifacts.get(key), str) and artifacts[key]
            ],
        })

    edges = [
        {
            "from": nodes[index]["agent"],
            "to": nodes[index + 1]["agent"],
            "label": "handoff",
        }
        for index in range(len(nodes) - 1)
    ]
    return {"nodes": nodes, "edges": edges}
