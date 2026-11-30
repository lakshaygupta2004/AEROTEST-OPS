from __future__ import annotations

import hashlib

from openpyxl import load_workbook

from agent_platform.services.workbook_service import AgentWorkbookService


def test_defect_lifecycle_sheet_contains_approval_and_replay_audit(tmp_path):
    run_id = "RUN-20261125-101010"
    defect = {
        "defect_id": "DEF-ABC123",
        "run_id": run_id,
        "story_id": "KEY-7",
        "stage": "Agent 5 Execution",
        "test_case_id": "KEY-7-TC-001",
        "summary": "Public search failed",
        "description": "The results page did not appear.",
        "category": "Automation",
        "evidence_classification": "REPLAY",
        "severity": "Major",
        "priority": "P1",
        "status": "CREATED",
        "approval_status": "approved",
        "jira_action_recommendation": (
            "Optional manual Jira transition; automatic status synchronization is disabled."
        ),
        "jira_issue_key": "KEY-55",
        "evidence": ["runs/RUN-20261125-101010/agent5/junit.xml"],
        "original_failure": {
            "summary": "Public search failed",
            "description": "The results page did not appear.",
        },
        "rerun_history": [{
            "run_id": "RUN-20261125-111111",
            "timestamp": "2026-11-25T11:11:11+00:00",
            "mode": "REPLAY",
            "result": "FIXED",
        }],
        "review_history": [{
            "action": "accept",
            "reviewer": "reviewer@example.test",
            "timestamp": "2026-11-25T10:20:00+00:00",
            "version": 2,
        }],
    }

    path = AgentWorkbookService().generate(
        run_id,
        tmp_path,
        {"run_id": run_id, "story_id": "KEY-7", "pending_defects": [defect]},
        {"rows": [], "summary": {}},
        {"summary": {}},
    )
    workbook = load_workbook(path, read_only=True, data_only=True)
    sheet = workbook["Defect Lifecycle"]
    row = {sheet.cell(1, column).value: sheet.cell(2, column).value
           for column in range(1, sheet.max_column + 1)}

    assert row["Defect ID"] == "DEF-ABC123"
    assert row["Evidence Classification"] == "REPLAY"
    assert row["Description"] == "The results page did not appear."
    assert row["Approval Decision"] == "APPROVED"
    assert row["Approved Flag"] == "YES"
    assert row["Jira Issue"] == "KEY-55"
    assert "manual" in row["Recommended Jira Action"].lower()
    assert row["Latest Rerun ID"] == "RUN-20261125-111111"
    assert row["Rerun Mode"] == "REPLAY"
    assert row["Rerun Outcome"] == "FIXED"
    assert "reviewer@example.test" in row["Review History"]
    workbook.close()
    assert len(hashlib.sha256(path.read_bytes()).hexdigest()) == 64
