from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_platform.orchestration.graph import build_graph
from agent_platform.services.automation_artifacts import AutomationArtifactStore
from agent_platform.services.automation_intake import assess_intake
from agent_platform.services.story_identity import identity_version


FIXTURE_RUN_ID = "RUN-20261119-000001"


def create_agent3_fixture(root: Path) -> dict[str, Any]:
    """Create a small persisted Agent 1–3 bundle owned by the current test."""
    root = Path(root)
    story_id = "KEY-1"
    run_root = root / "runs" / FIXTURE_RUN_ID
    story_root = run_root / "stories" / story_id
    story_root.mkdir(parents=True, exist_ok=True)

    requirements = [
        {
            "id": f"{story_id}-AC-{index:03d}",
            "requirement_type": "AC",
            "description": f"Verify fixture behavior {index}.",
            "source": "Acceptance Criteria",
            "status": "Ready",
            "source_lineage": [f"AC{index}"],
            "source_number": index,
        }
        for index in range(1, 8)
    ]
    scenarios = [
        {
            "id": f"{story_id}-TS-FUNC-{index:03d}",
            "kind": "Functional",
            "name": f"Verify fixture behavior {index}",
            "description": f"Observe fixture behavior {index}.",
            "requirement_ids": [requirements[index - 1]["id"]],
            "priority": "P1",
            "status": "Ready",
        }
        for index in range(1, 8)
    ]
    cases = []
    for index, scenario in enumerate(scenarios, start=1):
        eligible = index in {4, 5, 6}
        cases.append({
            "id": f"{story_id}-TC-{index:03d}",
            "scenario_id": scenario["id"],
            "requirement_ids": [requirements[index - 1]["id"]],
            "title": f"Verify fixture behavior {index}",
            "objective": f"Observe the result for fixture behavior {index}.",
            "priority": "P1",
            "steps": [{
                "step_number": 1,
                "action": f"Open the local replay state for behavior {index}.",
                "expected_observation": f"Replay state {index} is displayed.",
            }],
            "expected_result": f"Replay state {index} is displayed.",
            "automation_classification": "Automatable" if eligible else "Blocked",
            "automation_candidate": eligible,
            "status": "Ready" if eligible else "Needs clarification",
            "clarification": "" if eligible else "Fixture case is intentionally excluded.",
            "test_data_strategy": {
                "source": "REPLAY_FIXTURE" if eligible else "NEEDS_CLARIFICATION",
                "fields": [],
            },
        })

    source_issue = {
        "key": story_id,
        "summary": "Test-owned Agent 1–3 fixture",
        "description": "A test-owned persisted fixture for downstream replay coverage.",
        "raw_description": "A test-owned persisted fixture for downstream replay coverage.",
        "acceptance_criteria": [
            f"AC{index}: Verify fixture behavior {index}."
            for index in range(1, 8)
        ],
        "business_rules": [],
        "dependencies": [],
        "additional_requirement_fields": {},
        "url": "https://jira.example.test/browse/KEY-1",
    }
    fixture = {
        "story_id": story_id,
        "requirement_summary": source_issue["summary"],
        "requirement_clarifications": [],
        "technical_requirements": [],
        "ambiguities": [],
        "source_metadata": [],
        "source_statements": [],
        "source_sections": {},
        "project_test_policy": [],
        "requirement_counts": {},
        "requirements": requirements,
        "scenarios": scenarios,
        "scenario_quality_warnings": [],
        "cases": cases,
    }
    state = {
        "run_id": FIXTURE_RUN_ID,
        "selected_stories": [story_id],
        "mode": "replay",
        "focus": "test-owned fixture",
        "analysis_only": False,
        "story_summary": source_issue["summary"],
        "story_description": source_issue["description"],
        "acceptance_criteria": source_issue["acceptance_criteria"],
        "business_rules": [],
        "dependencies": [],
        "test_data": {},
        "use_openai": False,
        "source_issue": source_issue,
    }
    with identity_version(root / ".test-fixture-identity", story_id, FIXTURE_RUN_ID) as identity:
        result = build_graph(identity, fixture).invoke(state)

    store = AutomationArtifactStore(run_root / "agent4" / "upstream-artifacts.sqlite3")
    references = [
        store.save(FIXTURE_RUN_ID, story_id, kind, items)
        for kind, items in (
            ("requirements", result["requirements"]),
            ("scenarios", result["scenarios"]),
            ("test_cases", result["cases"]),
        )
    ]
    intake = assess_intake(
        {
            "requirements": result["requirements"],
            "scenarios": result["scenarios"],
            "test_cases": result["cases"],
        },
        upstream_artifact_id=references[2].artifact_id,
    )
    intake["input_artifacts"] = [reference.model_dump() for reference in references]
    result.update({
        "run_id": FIXTURE_RUN_ID,
        "story_id": story_id,
        "mode": "replay",
        "status": "COMPLETED_WITH_WARNINGS",
        "created_at": "2026-11-19T00:00:00+00:00",
        "source_issue": source_issue,
        "automation": {
            **result.get("automation", {}),
            "intake": intake,
            "planning_status": "AUTOMATION_PLAN_PENDING",
            "package_status": "NO_PACKAGE",
            "implemented_case_ids": [],
        },
        "execution": {"status": "NOT_STARTED", "execution_mode": "NOT_STARTED", "results": []},
        "artifacts": {},
    })
    story_root.mkdir(parents=True, exist_ok=True)
    (story_root / "source-snapshot.json").write_text(
        json.dumps({"run_id": FIXTURE_RUN_ID, "source_issue": source_issue}, indent=2),
        encoding="utf-8",
    )
    (run_root / "run.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
