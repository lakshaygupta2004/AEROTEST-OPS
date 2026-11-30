"""Dependency-aware planning for the six-agent execution pipeline."""

from __future__ import annotations

from collections.abc import Mapping
from enum import Enum
from typing import Any


class ExecutionMode(str, Enum):
    FULL_PIPELINE = "FULL_PIPELINE"
    SINGLE_AGENT = "SINGLE_AGENT"
    AGENT_RANGE = "AGENT_RANGE"
    RESUME_RUN = "RESUME_RUN"
    REPORT_ONLY = "REPORT_ONLY"


_AGENT_COUNT = 6
_AGENT_SPECS: dict[int, dict[str, Any]] = {
    1: {
        "required_inputs": [("jira_manual_source_input", "Jira/manual source")],
        "output_artifact": "validated_requirements",
    },
    2: {
        "required_inputs": [("validated_requirements", "Agent 1")],
        "output_artifact": "validated_scenarios",
    },
    3: {
        "required_inputs": [
            ("validated_requirements", "Agent 1"),
            ("validated_scenarios", "Agent 2"),
        ],
        "output_artifact": "approved_test_cases",
    },
    4: {
        "required_inputs": [
            ("approved_test_cases", "Agent 3"),
        ],
        "output_artifact": "approved_executable_automation",
    },
    5: {
        "required_inputs": [
            ("approved_executable_automation", "Agent 4"),
            ("valid_execution_configuration", "Execution configuration"),
        ],
        "output_artifact": "validated_selected_run_artifacts",
    },
    6: {
        "required_inputs": [
            ("validated_selected_run_artifacts", "Agent 5"),
        ],
        "output_artifact": "validated_report",
    },
}

_ACCEPTED_STATUSES = {
    "jira_manual_source_input": {
        "available",
        "jira",
        "manual",
        "present",
        "provided",
        "valid",
    },
    "validated_requirements": {"valid", "validated"},
    "validated_scenarios": {"valid", "validated"},
    "approved_test_cases": {"approved", "valid", "validated"},
    "existing_automation_repository": {"available", "existing", "present", "valid"},
    "approved_executable_automation": {"approved", "valid", "validated"},
    "valid_execution_configuration": {"available", "configured", "valid"},
    "validated_selected_run_artifacts": {"valid", "validated"},
    "validated_report": {"complete", "valid", "validated"},
}
_OUTDATED_STATUSES = {"expired", "outdated", "stale"}
_INVALID_STATUSES = {"invalid", "missing", "unavailable"}


def _validate_agent_number(value: int, name: str) -> int:
    if type(value) is not int or not 1 <= value <= _AGENT_COUNT:
        raise ValueError(f"{name} must be an integer from 1 through {_AGENT_COUNT}.")
    return value


def _artifact_state(
    inputs: Mapping[str, Any],
    artifact: str,
) -> tuple[str | None, str | None]:
    """Return a blocking reason, or (None, normalized status) for usable metadata."""
    metadata = inputs.get(artifact)
    if not isinstance(metadata, Mapping):
        return "missing" if artifact not in inputs else "invalid", None

    raw_status = metadata.get("status")
    status = raw_status.strip().lower().replace("-", "_") if isinstance(raw_status, str) else ""
    if status in _OUTDATED_STATUSES:
        return "outdated", status
    if status in _INVALID_STATUSES:
        return "invalid", status

    validity = metadata.get("valid", metadata.get("is_valid"))
    if type(validity) is not bool or not validity or not status:
        return "invalid", status or None
    if status not in _ACCEPTED_STATUSES[artifact]:
        return "invalid", status
    return None, status


def _selected_agents(
    mode: ExecutionMode,
    *,
    agent_number: int | None,
    start_agent: int | None,
    end_agent: int | None,
    last_successful_agent: int | None,
) -> list[int]:
    if mode is ExecutionMode.FULL_PIPELINE:
        return list(range(1, _AGENT_COUNT + 1))
    if mode is ExecutionMode.SINGLE_AGENT:
        if agent_number is None:
            raise ValueError("agent_number is required for SINGLE_AGENT mode.")
        return [_validate_agent_number(agent_number, "agent_number")]
    if mode is ExecutionMode.AGENT_RANGE:
        if start_agent is None or end_agent is None:
            raise ValueError("start_agent and end_agent are required for AGENT_RANGE mode.")
        start = _validate_agent_number(start_agent, "start_agent")
        end = _validate_agent_number(end_agent, "end_agent")
        if start > end:
            raise ValueError("start_agent must be less than or equal to end_agent.")
        return list(range(start, end + 1))
    if mode is ExecutionMode.RESUME_RUN:
        if last_successful_agent is None:
            raise ValueError("last_successful_agent is required for RESUME_RUN mode.")
        last = _validate_agent_number(last_successful_agent, "last_successful_agent")
        return list(range(last + 1, _AGENT_COUNT + 1))
    return [6]


def plan_agent_execution(
    mode: ExecutionMode | str,
    inputs: Mapping[str, Any] | None = None,
    *,
    agent_number: int | None = None,
    start_agent: int | None = None,
    end_agent: int | None = None,
    last_successful_agent: int | None = None,
    force_regeneration: bool = False,
) -> dict[str, Any]:
    """Build a deterministic, JSON-serializable execution plan.

    ``inputs`` maps canonical artifact names to metadata with a string ``status``
    and an explicit boolean ``valid`` (or ``is_valid``) value. An upstream
    artifact omitted from that mapping can satisfy a downstream stage only when
    its producer is selected and is itself able to reuse or generate the output
    earlier in this same plan.
    """
    try:
        selected_mode = mode if isinstance(mode, ExecutionMode) else ExecutionMode(mode)
    except (TypeError, ValueError) as error:
        supported = ", ".join(item.value for item in ExecutionMode)
        raise ValueError(f"mode must be one of: {supported}.") from error

    if type(force_regeneration) is not bool:
        raise TypeError("force_regeneration must be a boolean.")
    if inputs is None:
        inputs = {}
    if not isinstance(inputs, Mapping):
        raise TypeError("inputs must be a mapping of artifact names to metadata.")

    selected = _selected_agents(
        selected_mode,
        agent_number=agent_number,
        start_agent=start_agent,
        end_agent=end_agent,
        last_successful_agent=last_successful_agent,
    )
    selected_set = set(selected)
    planned: dict[int, dict[str, Any]] = {}
    agent_plans: list[dict[str, Any]] = []

    for agent_number_in_plan in selected:
        spec = _AGENT_SPECS[agent_number_in_plan]
        required_inputs = [
            {"artifact": artifact, "upstream_producer": producer}
            for artifact, producer in spec["required_inputs"]
        ]
        missing_details: list[dict[str, str]] = []
        resolved_inputs: list[dict[str, str]] = []

        for artifact, producer in spec["required_inputs"]:
            reason, _ = _artifact_state(inputs, artifact)
            if reason is None:
                resolved_inputs.append({"artifact": artifact, "source": "supplied"})
                continue

            producer_agent = next(
                (
                    number
                    for number, producer_spec in _AGENT_SPECS.items()
                    if producer_spec["output_artifact"] == artifact
                ),
                None,
            )
            producer_plan = planned.get(producer_agent) if producer_agent is not None else None
            can_be_generated = (
                producer_agent in selected_set
                and producer_agent is not None
                and producer_agent < agent_number_in_plan
                and producer_plan is not None
                and producer_plan["disposition"] != "BLOCKED_MISSING_INPUT"
            )
            if can_be_generated:
                resolved_inputs.append(
                    {
                        "artifact": artifact,
                        "source": f"{producer} (planned output)",
                    }
                )
                continue

            missing_details.append(
                {
                    "artifact": artifact,
                    "upstream_producer": producer,
                    "reason": reason,
                }
            )

        output_artifact = spec["output_artifact"]
        output_reason, _ = _artifact_state(inputs, output_artifact)

        if missing_details:
            disposition = "BLOCKED_MISSING_INPUT"
            rationale = "Required inputs are missing, invalid, or outdated."
        elif force_regeneration:
            disposition = "GENERATE"
            rationale = "Force regeneration requested; required inputs are validated."
        elif output_reason is None:
            disposition = "REUSED"
            rationale = f"Reusing validated output artifact '{output_artifact}'."
        else:
            disposition = "GENERATE"
            rationale = (
                f"Output artifact '{output_artifact}' is {output_reason}; "
                "required inputs are validated."
            )

        agent_plan = {
            "agent": agent_number_in_plan,
            "disposition": disposition,
            "required_inputs": required_inputs,
            "resolved_inputs": resolved_inputs,
            "missing_details": missing_details,
            "output_artifact": output_artifact,
            "rationale": rationale,
        }
        planned[agent_number_in_plan] = agent_plan
        agent_plans.append(agent_plan)

    return {
        "mode": selected_mode.value,
        "force_regeneration": force_regeneration,
        "selected_agents": selected,
        "agents": agent_plans,
    }


__all__ = ["ExecutionMode", "plan_agent_execution"]
