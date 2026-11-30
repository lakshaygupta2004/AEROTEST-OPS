import json

from agent_platform.models import CaseRecord
from agent_platform.config import (
    LIVE_BOOKING_ENABLED,
    LIVE_IRCTC_ENABLED,
    LIVE_JIRA_ENABLED,
    LIVE_LOGIN_POPUP_ENABLED,
    LIVE_OPENAI_ENABLED,
    LIVE_PAYMENT_ENABLED,
    LIVE_SEARCH_ENABLED,
)
from agent_platform.services.defect_service import DefectService
from run_local_demo import run_replay
from agent_platform.services.source_snapshot import (
    requirement_change_manifest,
    requirements_to_process,
)


def test_generated_case_model_includes_testing_type():
    case = CaseRecord.model_validate({
        "id": "KEY-1-TC-001",
        "scenario_id": "KEY-1-SC-001",
        "title": "Verify search",
        "objective": "Verify search",
        "testing_type": "Functional",
    })
    assert case.testing_type == "Functional"


def test_replay_run_persists_no_live_execution_policy(tmp_path):
    run = run_replay(
        "KEY-1",
        "RUN-20261121-173701",
        tmp_path,
        story_summary="Search",
        acceptance_criteria=["The user can search for a route."],
    )
    policy = run["execution_policy"]
    assert run["execution"]["live_execution"] is False
    assert policy["live_jira_permitted"] is LIVE_JIRA_ENABLED
    assert policy["live_openai_permitted"] is LIVE_OPENAI_ENABLED
    assert policy["live_irctc_permitted"] is LIVE_IRCTC_ENABLED
    assert policy["live_search_permitted"] is LIVE_SEARCH_ENABLED
    assert policy["live_login_permitted"] is LIVE_LOGIN_POPUP_ENABLED
    assert policy["live_booking_permitted"] is LIVE_BOOKING_ENABLED
    assert policy["live_payment_permitted"] is LIVE_PAYMENT_ENABLED
    expected_classification = (
        "LIVE_CAPABLE_SEPARATE_APPROVAL_REQUIRED"
        if LIVE_IRCTC_ENABLED
        else "REPLAY_OR_DISCOVERY_ONLY"
    )
    assert policy["classification"] == expected_classification
    assert any("feature-gated" in item for item in run["project_test_policy"])


def test_two_runs_reuse_unchanged_requirements_scenarios_and_cases(tmp_path):
    first = run_replay(
        "KEY-700",
        "RUN-20261121-180001",
        tmp_path,
        story_summary="Search flight routes",
        acceptance_criteria=["The user can search for a route."],
    )
    first_run = json.loads((tmp_path / first["artifacts"]["run"]).read_text(encoding="utf-8"))

    second = run_replay(
        "KEY-700",
        "RUN-20261121-180002",
        tmp_path,
        story_summary="Search flight routes",
        acceptance_criteria=["The user can search for a route."],
        source_issue={
            "key": "KEY-700",
            "summary": "Search flight routes",
            "raw_description": "The user can search for a route.",
            "description": "The user can search for a route.",
            "acceptance_criteria": ["The user can search for a route."],
            "business_rules": [],
            "dependencies": [],
        },
    )
    second_run = json.loads((tmp_path / second["artifacts"]["run"]).read_text(encoding="utf-8"))

    incremental = second_run["incremental_processing"]
    assert incremental["baseline_run_id"] == first_run["run_id"]
    assert incremental["requirements_reused"]
    assert incremental["scenarios_reused"]
    assert incremental["test_cases_reused"]


def test_requirements_change_manifest_only_processes_added_or_modified():
    previous = [
        {"id": "KEY-1-REQ-001", "requirement_type": "AC", "description": "Search", "source": "AC"},
        {"id": "KEY-1-REQ-002", "requirement_type": "AC", "description": "Old rule", "source": "AC"},
    ]
    current = [
        {"id": "KEY-1-REQ-001", "requirement_type": "AC", "description": "Search", "source": "AC"},
        {"id": "KEY-1-REQ-002", "requirement_type": "AC", "description": "New rule", "source": "AC"},
        {"id": "KEY-1-REQ-003", "requirement_type": "AC", "description": "Added rule", "source": "AC"},
    ]

    manifest = requirement_change_manifest(previous, current, baseline_run_id="RUN-OLD")
    assert manifest["baseline_run_id"] == "RUN-OLD"
    assert manifest["impacted_requirement_ids"] == ["KEY-1-REQ-002", "KEY-1-REQ-003"]
    assert manifest["reused_without_reprocessing"] == ["KEY-1-REQ-001"]
    assert [item["id"] for item in requirements_to_process(previous, current)] == [
        "KEY-1-REQ-002", "KEY-1-REQ-003",
    ]


def test_defect_requires_human_approval_before_creation():
    service = DefectService()
    draft = service.create_draft({"summary": "Search failed"})
    assert draft["approval_status"] == "pending"
    assert service.approved() == []

    approved = service.approve_draft(draft["defect_id"], "QA Reviewer", "Confirmed")
    assert approved["approval_status"] == "approved"
    assert service.approved()[0]["summary"] == "Search failed"


def test_pending_defect_can_be_edited_rejected_or_approved():
    service = DefectService()
    draft = service.create_draft({"summary": "Original defect"})
    edited = service.edit_draft(draft["defect_id"], {
        "summary": "Edited defect",
        "severity": "Major",
        "test_case_id": "KEY-7-TC-001",
    }, editor="Human Reviewer", expected_version=draft["version"])
    assert edited["review_history"][-1]["reviewer"] == "Human Reviewer"
    assert edited["summary"] == "Edited defect"
    assert edited["severity"] == "Major"
    assert edited["approval_status"] == "pending"

    approved = service.approve_draft(edited["defect_id"], "Human Reviewer", "Confirm")
    assert approved["approval_status"] == "approved"


def test_defect_rejection_is_not_approved():
    service = DefectService()
    draft = service.create_draft({"summary": "Flaky observation"})
    rejected = service.reject_draft(draft["defect_id"], "QA Lead", "Not reproducible")
    assert rejected["approval_status"] == "rejected"
    assert service.approved() == []
