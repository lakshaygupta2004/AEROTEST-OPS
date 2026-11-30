from agent_platform.agents.automation_agent import AutomationAgent
from agent_platform.agents.execution_agent import ExecutionAgent


def test_agent_four_creates_preview_for_ready_safe_test_cases_only():
    plan = AutomationAgent().run(
        "KEY-1",
        [
            {
                "id": "KEY-1-TC-001",
                "title": "Search a supported route",
                "objective": "Verify the results page shows the selected route.",
                "status": "Ready",
                "steps": [
                    {
                        "number": 1,
                        "action": "Search using the supplied route",
                        "expected_observation": "The results page shows the selected route.",
                    }
                ],
            },
            {
                "id": "KEY-1-TC-002",
                "title": "Complete booking",
                "objective": "Book a flight",
                "status": "Ready",
                "steps": [
                    {
                        "number": 1,
                        "action": "Book the selected flight",
                        "expected_observation": "The booking is completed.",
                    }
                ],
            },
            {
                "id": "KEY-1-TC-003",
                "title": "Blocked case",
                "status": "Blocked",
                "steps": [],
            },
        ],
    )

    assert plan.status == "plan_only"
    assert plan.script_case_ids == ["KEY-1-TC-001"]
    assert "Scenario: Search a supported route" in plan.script_preview
    assert "KEY-1-TC-002" not in plan.script_preview
    assert "KEY-1-TC-003" not in plan.script_preview


def test_agent_five_replay_does_not_claim_execution_or_zero_defects():
    result = ExecutionAgent().run("KEY-1", "chrome", "RUN-20261117-134904")

    assert result.status == "NOT_EXECUTED"
    assert result.defects == []
    assert "No defect-free result is implied" in result.defect_assessment
