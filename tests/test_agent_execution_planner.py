import json

import pytest

from agent_platform.services.agent_execution_planner import (
    ExecutionMode,
    plan_agent_execution,
)


def _metadata(status="validated", valid=True):
    return {"status": status, "valid": valid}


def _pipeline_inputs():
    return {
        "jira_manual_source_input": _metadata("provided"),
        "existing_automation_repository": _metadata("available"),
        "valid_execution_configuration": _metadata("configured"),
    }


def _agent(plan, number):
    return next(item for item in plan["agents"] if item["agent"] == number)


def test_full_pipeline_plans_dependencies_in_order_and_is_json_serializable():
    plan = plan_agent_execution(ExecutionMode.FULL_PIPELINE, _pipeline_inputs())

    assert plan["selected_agents"] == [1, 2, 3, 4, 5, 6]
    assert [item["disposition"] for item in plan["agents"]] == ["GENERATE"] * 6
    assert _agent(plan, 2)["resolved_inputs"] == [
        {
            "artifact": "validated_requirements",
            "source": "Agent 1 (planned output)",
        }
    ]
    assert _agent(plan, 3)["resolved_inputs"] == [
        {
            "artifact": "validated_requirements",
            "source": "Agent 1 (planned output)",
        },
        {"artifact": "validated_scenarios", "source": "Agent 2 (planned output)"},
    ]
    assert json.loads(json.dumps(plan)) == plan


def test_single_agent_reports_exact_missing_input_and_upstream_producer():
    plan = plan_agent_execution("SINGLE_AGENT", {}, agent_number=3)

    assert plan["selected_agents"] == [3]
    assert _agent(plan, 3)["disposition"] == "BLOCKED_MISSING_INPUT"
    assert _agent(plan, 3)["missing_details"] == [
        {
            "artifact": "validated_requirements",
            "upstream_producer": "Agent 1",
            "reason": "missing",
        },
        {
            "artifact": "validated_scenarios",
            "upstream_producer": "Agent 2",
            "reason": "missing",
        },
    ]


@pytest.mark.parametrize(
    ("metadata", "expected_reason"),
    [
        (_metadata("validated", False), "invalid"),
        (_metadata("outdated", True), "outdated"),
        ({"status": "validated"}, "invalid"),
        ({"valid": True}, "invalid"),
    ],
)
def test_invalid_or_outdated_required_input_blocks(metadata, expected_reason):
    plan = plan_agent_execution(
        "SINGLE_AGENT",
        {"validated_requirements": metadata},
        agent_number=2,
    )

    assert _agent(plan, 2)["disposition"] == "BLOCKED_MISSING_INPUT"
    assert _agent(plan, 2)["missing_details"] == [
        {
            "artifact": "validated_requirements",
            "upstream_producer": "Agent 1",
            "reason": expected_reason,
        }
    ]


def test_agent_range_is_inclusive():
    plan = plan_agent_execution(
        "AGENT_RANGE",
        _pipeline_inputs(),
        start_agent=2,
        end_agent=4,
    )

    assert plan["selected_agents"] == [2, 3, 4]
    assert [item["agent"] for item in plan["agents"]] == [2, 3, 4]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"agent_number": 0}, "agent_number"),
        ({"agent_number": 7}, "agent_number"),
        ({"agent_number": True}, "agent_number"),
    ],
)
def test_single_agent_rejects_numbers_outside_one_through_six(kwargs, message):
    with pytest.raises(ValueError, match=message):
        plan_agent_execution("SINGLE_AGENT", {}, **kwargs)


def test_agent_range_rejects_reversed_or_out_of_bounds_endpoints():
    with pytest.raises(ValueError, match="less than or equal"):
        plan_agent_execution(
            "AGENT_RANGE", {}, start_agent=4, end_agent=3
        )
    with pytest.raises(ValueError, match="end_agent"):
        plan_agent_execution(
            "AGENT_RANGE", {}, start_agent=1, end_agent=7
        )


def test_validated_output_is_reused_and_force_only_changes_disposition():
    inputs = {
        "validated_requirements": _metadata(),
        "validated_scenarios": _metadata(),
        "approved_test_cases": _metadata("approved"),
    }
    reused = plan_agent_execution("SINGLE_AGENT", inputs, agent_number=3)
    forced = plan_agent_execution(
        "SINGLE_AGENT",
        inputs,
        agent_number=3,
        force_regeneration=True,
    )

    assert _agent(reused, 3)["disposition"] == "REUSED"
    assert _agent(forced, 3)["disposition"] == "GENERATE"
    assert "Force regeneration" in _agent(forced, 3)["rationale"]


def test_agent4_replay_only_requires_validated_test_cases_not_an_existing_repository():
    plan = plan_agent_execution(
        "SINGLE_AGENT",
        {"approved_test_cases": _metadata("approved")},
        agent_number=4,
    )

    assert _agent(plan, 4)["disposition"] == "GENERATE"
    assert _agent(plan, 4)["missing_details"] == []


def test_force_regeneration_does_not_bypass_missing_input_validation():
    plan = plan_agent_execution(
        "SINGLE_AGENT",
        {"approved_test_cases": _metadata("approved")},
        agent_number=3,
        force_regeneration=True,
    )

    assert _agent(plan, 3)["disposition"] == "BLOCKED_MISSING_INPUT"
    assert [detail["artifact"] for detail in _agent(plan, 3)["missing_details"]] == [
        "validated_requirements",
        "validated_scenarios",
    ]


def test_resume_starts_after_last_successful_agent_and_checks_inputs():
    plan = plan_agent_execution(
        "RESUME_RUN",
        {"existing_automation_repository": _metadata("available")},
        last_successful_agent=3,
    )

    assert plan["selected_agents"] == [4, 5, 6]
    assert _agent(plan, 4)["disposition"] == "BLOCKED_MISSING_INPUT"
    assert _agent(plan, 4)["missing_details"] == [
        {
            "artifact": "approved_test_cases",
            "upstream_producer": "Agent 3",
            "reason": "missing",
        }
    ]


def test_resume_can_finish_when_prior_artifacts_are_explicitly_validated():
    plan = plan_agent_execution(
        "RESUME_RUN",
        {
            "approved_executable_automation": _metadata("approved"),
            "valid_execution_configuration": _metadata("valid"),
            "validated_selected_run_artifacts": _metadata(),
        },
        last_successful_agent=4,
    )

    assert plan["selected_agents"] == [5, 6]
    assert [_agent(plan, number)["disposition"] for number in [5, 6]] == [
        "REUSED",
        "GENERATE",
    ]


def test_report_only_never_schedules_earlier_agents_and_requires_run_artifacts():
    plan = plan_agent_execution("REPORT_ONLY", {})

    assert plan["selected_agents"] == [6]
    assert [item["agent"] for item in plan["agents"]] == [6]
    assert _agent(plan, 6)["disposition"] == "BLOCKED_MISSING_INPUT"
    assert _agent(plan, 6)["missing_details"] == [
        {
            "artifact": "validated_selected_run_artifacts",
            "upstream_producer": "Agent 5",
            "reason": "missing",
        }
    ]


def test_mode_specific_arguments_and_mode_name_are_validated():
    with pytest.raises(ValueError, match="agent_number is required"):
        plan_agent_execution("SINGLE_AGENT", {})
    with pytest.raises(ValueError, match="last_successful_agent"):
        plan_agent_execution("RESUME_RUN", {})
    with pytest.raises(ValueError, match="mode must be one of"):
        plan_agent_execution("UNKNOWN", {})
