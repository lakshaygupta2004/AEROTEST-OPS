import json

import pytest

from agent_platform.services.defect_service import (
    DefectService,
    load_defects,
    save_defects,
)


def _draft(**values):
    return {
        "run_id": "RUN-20261125-101010",
        "story_id": "KEY-7",
        "stage": "Agent 5 Execution",
        "category": "Automation",
        "failure_key": "LIVE_TEST_FAILURE",
        "test_case_id": "KEY-7-TC-001",
        "summary": "Public search failed",
        "description": "The results page did not appear.",
        "severity": "Major",
        **values,
    }


def test_failure_drafts_are_stable_deduplicated_and_keep_original_evidence():
    service = DefectService()
    first = service.create_draft(_draft(evidence=["runs/RUN-20261125-101010/junit.xml"]))
    duplicate = service.create_draft(_draft(
        run_id="RUN-20261125-101011",
        evidence=["runs/RUN-20261125-101011/junit.xml"],
    ))

    assert first["defect_id"] == duplicate["defect_id"]
    assert duplicate["occurrences"] == ["RUN-20261125-101010", "RUN-20261125-101011"]
    assert first["approval_status"] == "pending"
    assert first["original_failure"]["summary"] == "Public search failed"
    assert first["evidence"] == ["runs/RUN-20261125-101010/junit.xml"]


def test_failure_capture_ignores_non_fail_results_and_creates_pending_defect():
    run = {
        "run_id": "RUN-20261125-101010",
        "story_id": "KEY-7",
        "status": "COMPLETED",
        "execution": {
            "status": "FAILED",
            "execution_mode": "REPLAY_BROWSER_MOCK",
            "live_execution": False,
            "failure_classification": "PYTEST_FAILURE",
            "results": [
                {"test_case_id": "KEY-7-TC-001", "status": "FAIL"},
                {"test_case_id": "KEY-7-TC-002", "status": "SKIPPED"},
            ],
            "artifacts": {
                "junit_xml": "runs/RUN-20261125-101010/agent5/junit.xml",
                "unsafe": "../outside.txt",
            },
        },
    }

    captured = DefectService().capture_run_failures(run)

    assert len(captured) == 1
    assert captured[0]["approval_status"] == "pending"
    assert captured[0]["test_case_id"] == "KEY-7-TC-001"
    assert captured[0]["evidence_classification"] == "REPLAY"
    assert captured[0]["evidence"] == ["runs/RUN-20261125-101010/agent5/junit.xml"]


def test_edit_transition_and_rerun_history_are_audited_and_version_checked():
    service = DefectService()
    draft = service.create_draft(_draft())
    defect_id = draft["defect_id"]
    edited = service.edit_draft(
        defect_id,
        {"summary": "Updated summary", "category": "Functional", "severity": "Minor"},
        editor="reviewer@example.test",
        expected_version=1,
    )
    accepted = service.approve_draft(
        defect_id, "reviewer@example.test", "Verified failure",
        expected_version=edited["version"],
    )
    rerun = service.record_rerun(
        defect_id, "RUN-20261125-111111", "REPLAY", "FIXED",
        test_case_id="KEY-7-TC-001",
    )

    assert accepted["approval_status"] == "approved"
    assert accepted["status"] == "ACCEPTED"
    assert accepted["review_history"][1]["before"]["summary"] == "Public search failed"
    assert accepted["review_history"][1]["after"]["severity"] == "Minor"
    accepted_event = next(
        event for event in accepted["review_history"] if event["action"] == "accept"
    )
    assert accepted_event["before"]["approval_status"] == "pending"
    assert accepted_event["after"]["approval_status"] == "approved"
    assert rerun["rerun_outcome"] == "FIXED"
    assert rerun["status"] == "RETEST_PASSED"
    assert "manually" in rerun["jira_action_recommendation"]
    assert rerun["rerun_history"][0]["mode"] == "REPLAY"
    with pytest.raises(ValueError, match="updated elsewhere"):
        service.edit_draft(defect_id, {"summary": "Stale edit"}, expected_version=1)
    with pytest.raises(ValueError, match="Cannot reject"):
        service.reject_draft(defect_id, "reviewer@example.test")
    with pytest.raises(ValueError, match="Live defect reruns"):
        service.record_rerun(defect_id, "RUN-20261125-121212", "LIVE", "FIXED")


@pytest.mark.parametrize("action,approval,status", [
    ("reject", "rejected", "REJECTED"),
    ("ignore", "ignored", "IGNORED"),
])
def test_reject_and_ignore_are_terminal_human_decisions(action, approval, status):
    service = DefectService()
    draft = service.create_draft(_draft())
    result = service.transition(
        draft["defect_id"], action, "reviewer@example.test",
        expected_version=draft["version"],
    )

    assert result["approval_status"] == approval
    assert result["status"] == status
    assert result["review_history"][-1]["reviewer"] == "reviewer@example.test"
    with pytest.raises(ValueError):
        service.approve_draft(draft["defect_id"], "reviewer@example.test")


def test_unapproved_or_rejected_defects_cannot_sync_to_jira():
    service = DefectService()
    pending = service.create_draft(_draft())
    with pytest.raises(ValueError, match="Only a human-accepted"):
        service.jira_issue(pending["defect_id"], "KEY-55", "reviewer")
    accepted = service.approve_draft(pending["defect_id"], "reviewer")
    created = service.jira_issue(accepted["defect_id"], "KEY-55", "reviewer")
    assert created["status"] == "CREATED"
    rejected_service = DefectService()
    rejected = rejected_service.reject_draft(
        rejected_service.create_draft(_draft())["defect_id"], "reviewer",
    )
    with pytest.raises(ValueError, match="Only a human-accepted"):
        rejected_service.jira_sync_failed(rejected["defect_id"], "reviewer", "offline")


def test_successful_jira_retry_clears_current_error_and_preserves_failure_history():
    service = DefectService()
    draft = service.create_draft(_draft())
    accepted = service.approve_draft(draft["defect_id"], "reviewer")
    failed = service.jira_sync_failed(
        accepted["defect_id"], "reviewer", "Jira temporarily unavailable",
    )

    synced = service.jira_issue(
        failed["defect_id"], "KEY-88", "reviewer",
    )

    assert synced["jira_sync_status"] == "SYNCED"
    assert "jira_sync_error" not in synced
    actions = [event["action"] for event in synced["review_history"]]
    assert "jira_sync_failed" in actions
    assert actions[-1] == "jira_created"


def test_defect_store_round_trips_atomically_and_rejects_malformed_data(tmp_path):
    path = tmp_path / "defects" / "pending.json"
    defects = [DefectService().create_draft(_draft())]

    save_defects(path, defects)

    assert load_defects(path) == defects
    path.write_text(json.dumps({"not": "a list"}), encoding="utf-8")
    with pytest.raises(ValueError, match="JSON list"):
        load_defects(path)


def test_defect_text_redacts_credential_like_values():
    result = DefectService().create_draft(_draft(
        description="Request failed with api_key=sk-secret123456 and Bearer abcdef123",
    ))
    assert "sk-secret123456" not in result["description"]
    assert "abcdef123" not in result["description"]


def test_edits_require_an_editor_and_preserve_original_failure():
    service = DefectService()
    draft = service.create_draft(_draft())
    with pytest.raises(ValueError, match="editor identity"):
        service.edit_draft(
            draft["defect_id"], {"summary": "Changed"}, expected_version=draft["version"],
        )

    updated = service.edit_draft(
        draft["defect_id"],
        {"summary": "Changed", "description": "Updated description"},
        editor="reviewer@example.test",
        expected_version=draft["version"],
    )

    assert updated["summary"] == "Changed"
    assert updated["original_failure"]["summary"] == "Public search failed"
    assert updated["review_history"][-1]["reviewer"] == "reviewer@example.test"
