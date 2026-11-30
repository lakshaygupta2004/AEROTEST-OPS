from __future__ import annotations

import hashlib
import json

import pytest
from openpyxl import load_workbook

from run_local_demo import run_replay
from ui import app as dashboard


def _post(client, url: str, data: dict[str, str]):
    client.get("/runs/new")
    with client.session_transaction() as session:
        token = session["csrf_token"]
    return client.post(
        url,
        data={**data, "csrf_token": token},
        follow_redirects=False,
    )


def test_defect_ui_audits_edits_jira_sync_and_safe_rerun(tmp_path, monkeypatch):
    source_run = run_replay("KEY-7", "RUN-20261125-101010", tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    monkeypatch.setattr(dashboard, "LIVE_JIRA_ENABLED", True)
    client = dashboard.app.test_client()
    jira_calls = []
    jira_failure = False
    assert b"Jira status synchronization is disabled" in client.get(
        f"/run/{source_run['run_id']}/defects"
    ).data

    class MockJiraClient:
        def create_issue(self, project_key, summary, description, **kwargs):
            if jira_failure:
                raise dashboard.JiraClientError("Jira is unavailable")
            jira_calls.append(("create", project_key, summary, description, kwargs))
            return {"key": "KEY-55"}

        def update_issue(self, issue_key, summary, description):
            if jira_failure:
                raise dashboard.JiraClientError("Jira is unavailable")
            jira_calls.append(("update", issue_key, summary, description))

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", MockJiraClient)
    test_case_id = source_run["cases"][0]["id"]

    created = _post(client, f"/run/{source_run['run_id']}/defects/draft", {
        "summary": "Public search failed",
        "description": "Results did not appear.",
        "stage": "Agent 5 Execution",
        "category": "Automation",
        "severity": "Major",
        "priority": "P1",
        "test_case_id": test_case_id,
        "reviewer": "reporter@example.test",
    })
    assert created.status_code == 302
    defect_store = tmp_path / "runs" / source_run["run_id"] / "defects" / "pending.json"
    defect = json.loads(defect_store.read_text(encoding="utf-8"))[0]
    assert defect["evidence_classification"] == "REPLAY"
    defect_id = defect["defect_id"]

    edited = _post(client, f"/run/{source_run['run_id']}/defects/{defect_id}/edit", {
        "summary": "Public search results not shown",
        "description": "The results page did not appear.",
        "category": "Functional",
        "severity": "Minor",
        "priority": "P2",
        "test_case_id": test_case_id,
        "reviewer": "reviewer@example.test",
        "version": str(defect["version"]),
    })
    assert edited.status_code == 302
    defect = json.loads(defect_store.read_text(encoding="utf-8"))[0]
    assert defect["review_history"][-1]["before"]["summary"] == "Public search failed"

    accepted = _post(client, f"/run/{source_run['run_id']}/defects/{defect_id}/approve", {
        "reviewer": "reviewer@example.test",
        "confirm_action": "yes",
        "version": str(defect["version"]),
    })
    assert accepted.status_code == 302
    assert jira_calls == []
    defect = json.loads(defect_store.read_text(encoding="utf-8"))[0]
    assert defect["status"] == "ACCEPTED"

    sync = _post(client, f"/run/{source_run['run_id']}/defects/{defect_id}/jira", {
        "reviewer": "reviewer@example.test",
        "confirm_sync": "yes",
    })
    assert sync.status_code == 302
    assert jira_calls[0][0] == "create"
    defect = json.loads(defect_store.read_text(encoding="utf-8"))[0]
    assert defect["jira_issue_key"] == "KEY-55"
    assert defect["status"] == "CREATED"

    workbook_path = tmp_path / "runs" / source_run["run_id"] / "reports" / "agent-workflow.xlsx"
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    lifecycle = workbook["Defect Lifecycle"]
    columns = {lifecycle.cell(1, column).value: column
               for column in range(1, lifecycle.max_column + 1)}
    assert lifecycle.cell(2, columns["Approved Flag"]).value == "YES"
    assert lifecycle.cell(2, columns["Jira Issue"]).value == "KEY-55"
    workbook.close()

    real_run_replay = run_replay
    rerun_modes = []

    def replay_only(*args, **kwargs):
        rerun_modes.append(kwargs.get("use_openai"))
        assert kwargs.get("use_openai") is False
        return real_run_replay(*args, **kwargs)

    monkeypatch.setattr(dashboard, "run_replay", replay_only)
    rerun = _post(client, f"/run/{source_run['run_id']}/defects/{defect_id}/rerun", {
        "confirm_rerun": "yes",
    })
    assert rerun.status_code == 302
    assert rerun_modes == [False]
    defect = json.loads(defect_store.read_text(encoding="utf-8"))[0]
    assert defect["rerun_history"][-1]["mode"] == "REPLAY"
    assert defect["rerun_history"][-1]["result"] == "INCONCLUSIVE"
    assert defect["status"] == "RETEST_REQUIRED"
    assert "no automatic Jira transition" in defect["jira_action_recommendation"]

    def failed_replay(*_args, **_kwargs):
        assert len(_args) == 3
        assert _kwargs.get("use_openai") is False
        raise RuntimeError("Replay runner unavailable")

    monkeypatch.setattr(dashboard, "run_replay", failed_replay)
    failed_rerun = _post(client, f"/run/{source_run['run_id']}/defects/{defect_id}/rerun", {
        "confirm_rerun": "yes",
    })
    assert failed_rerun.status_code == 302
    defect = json.loads(defect_store.read_text(encoding="utf-8"))[0]
    assert defect["rerun_history"][-1]["result"] == "INCONCLUSIVE"
    assert defect["rerun_history"][-1]["run_available"] is False
    assert defect["rerun_history"][-1]["error"] == "Replay runner unavailable"

    jira_failure = True
    failed_sync = _post(client, f"/run/{source_run['run_id']}/defects/{defect_id}/jira", {
        "reviewer": "reviewer@example.test",
        "confirm_sync": "yes",
    })
    assert failed_sync.status_code == 502
    defect = json.loads(defect_store.read_text(encoding="utf-8"))[0]
    assert defect["jira_sync_status"] == "FAILED_RETRYABLE"
    assert "Jira is unavailable" in defect["jira_sync_error"]


@pytest.mark.parametrize("reason", [
    "live scope is missing source-backed data: route and departure offset.",
    "live scope has unsupported airport code XXX.",
    "live scope requires different airports.",
    "live scope has an invalid return date.",
])
def test_live_preflight_mismatch_creates_replay_defect_and_refreshes_workbook(
    tmp_path, monkeypatch, reason,
):
    source_run = run_replay("KEY-1", "RUN-20261125-161010", tmp_path)
    run_id = source_run["run_id"]
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    monkeypatch.setattr(dashboard, "LIVE_IRCTC_ENABLED", True)
    monkeypatch.setattr(dashboard, "LIVE_SEARCH_ENABLED", True)

    def blocked_preflight(_run_id, _root):
        raise ValueError(f"BLOCKED_CASE_SCRIPT_MISMATCH: KEY-1 {reason}")

    def unexpected_jira():
        pytest.fail("Pending preflight defects must not contact Jira")

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", unexpected_jira)

    monkeypatch.setattr(dashboard, "run_live_irctc_key6", blocked_preflight)
    client = dashboard.app.test_client()
    response = _post(client, f"/run/{run_id}/automation/live", {})

    assert response.status_code == 409
    assert b"BLOCKED_CASE_SCRIPT_MISMATCH" in response.data
    run_root = tmp_path / "runs" / run_id
    run_data = json.loads((run_root / "run.json").read_text(encoding="utf-8"))
    defects_path = run_root / "defects" / "pending.json"
    defects = json.loads(defects_path.read_text(encoding="utf-8"))

    assert len(defects) == 1
    defect = defects[0]
    assert defect["failure_classification"] == "BLOCKED_CASE_SCRIPT_MISMATCH"
    assert defect["stage"] == "Agent 4 live preflight"
    assert defect["category"] == "Data"
    assert defect["approval_status"] == "pending"
    assert defect["evidence_classification"] == "REPLAY"
    assert defect["evidence"]
    evidence_path = tmp_path / defect["evidence"][0]
    assert evidence_path.resolve().is_relative_to(run_root.resolve())
    assert reason in defect["description"]
    assert not defect.get("jira_issue_key")
    page = client.get(f"/run/{run_id}/defects")
    assert defect["defect_id"].encode() in page.data
    assert reason.encode() in page.data
    evidence = json.loads(evidence_path.read_text(encoding="utf-8"))
    assert evidence["execution_started"] is False
    assert evidence["evidence_classification"] == "REPLAY"
    assert run_data["mode"] == "replay"
    assert run_data["pending_defects"][0]["defect_id"] == defect["defect_id"]
    assert run_data["automation"]["live_preflight_status"] == (
        "BLOCKED_CASE_SCRIPT_MISMATCH"
    )

    workbook_path = run_root / "reports" / "agent-workflow.xlsx"
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    lifecycle = workbook["Defect Lifecycle"]
    columns = {
        lifecycle.cell(1, column).value: column
        for column in range(1, lifecycle.max_column + 1)
    }
    assert lifecycle.max_row == 2
    assert lifecycle.cell(2, columns["Defect ID"]).value == defect["defect_id"]
    assert lifecycle.cell(2, columns["Approval Decision"]).value == "PENDING"
    assert lifecycle.cell(2, columns["Approved Flag"]).value == "NO"
    workbook.close()
    assert run_data["artifact_registry"]["agent_workbook"]["sha256"] == (
        hashlib.sha256(workbook_path.read_bytes()).hexdigest()
    )

    repeated = _post(client, f"/run/{run_id}/automation/live", {})
    assert repeated.status_code == 409
    assert len(json.loads(defects_path.read_text(encoding="utf-8"))) == 1


def test_non_source_backed_live_blocker_is_not_created_as_a_defect(
    tmp_path, monkeypatch,
):
    run_id = "RUN-20261125-161011"
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")

    defects, report_error = dashboard._record_live_preflight_blocker(
        run_id,
        {"run_id": run_id, "story_id": "KEY-1", "mode": "replay"},
        "BLOCKED_CASE_SCRIPT_MISMATCH: no eligible case passed live locator checks.",
    )

    assert defects == []
    assert report_error is None
    assert not (tmp_path / "runs" / run_id / "defects" / "pending.json").exists()


@pytest.mark.parametrize("run_id", ["RUN-20261125-161012", "RUN-20261125-161013"])
def test_failed_jira_creation_can_be_explicitly_retried_after_acceptance(
    tmp_path, monkeypatch, run_id,
):
    source_run = run_replay("KEY-1", run_id, tmp_path)
    run_id = source_run["run_id"]
    run_path = tmp_path / "runs" / run_id / "run.json"
    persisted = json.loads(run_path.read_text(encoding="utf-8"))
    persisted["source_issue"] = {"key": "KEY-1"}
    run_path.write_text(json.dumps(persisted), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    monkeypatch.setattr(dashboard, "LIVE_JIRA_ENABLED", True)
    monkeypatch.setattr(dashboard, "JIRA_PROJECT_KEY", "OTHER")
    attempts = []

    class RetryableJiraClient:
        def create_issue(self, project_key, summary, description, **kwargs):
            attempts.append((project_key, summary, description, kwargs))
            assert project_key == "KEY"
            assert kwargs["issue_type"] == "Bug"
            if len(attempts) == 1:
                raise dashboard.JiraClientError("Jira search unavailable")
            return {"key": "KEY-88"}

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", RetryableJiraClient)
    client = dashboard.app.test_client()
    draft_response = _post(client, f"/run/{run_id}/defects/draft", {
        "summary": "Accepted issue needs Jira creation",
        "description": "Jira creation initially failed.",
        "stage": "Agent 4",
        "category": "Integration",
        "severity": "Major",
        "reviewer": "reporter@example.test",
    })
    assert draft_response.status_code == 302
    store = tmp_path / "runs" / run_id / "defects" / "pending.json"
    defect = json.loads(store.read_text(encoding="utf-8"))[0]
    accepted_response = _post(client, f"/run/{run_id}/defects/{defect['defect_id']}/approve", {
        "reviewer": "reviewer@example.test",
        "confirm_action": "yes",
        "version": str(defect["version"]),
        "sync_jira": "yes",
    })
    assert accepted_response.status_code == 502
    failed = json.loads(store.read_text(encoding="utf-8"))[0]
    assert failed["approval_status"] == "approved"
    assert failed["jira_sync_status"] == "FAILED_RETRYABLE"
    assert not failed.get("jira_issue_key")
    assert b"Retry Jira creation" in client.get(f"/run/{run_id}/defects").data

    retry = _post(client, f"/run/{run_id}/defects/{defect['defect_id']}/jira", {
        "reviewer": "reviewer@example.test",
        "confirm_sync": "yes",
    })
    assert retry.status_code == 302
    synced = json.loads(store.read_text(encoding="utf-8"))[0]
    assert synced["jira_issue_key"] == "KEY-88"
    assert synced["jira_sync_status"] == "SYNCED"
    assert synced["approval_status"] == "approved"
    assert len(attempts) == 2
    assert attempts[0][3]["idempotency_label"] == attempts[1][3]["idempotency_label"]
    identity = hashlib.sha256(f"{run_id}:{defect['defect_id']}".encode()).hexdigest()[:32]
    assert attempts[0][3]["idempotency_label"] == f"aerotest-defect-{identity.upper()}"
    assert f"Run: {run_id}" in attempts[0][2]
