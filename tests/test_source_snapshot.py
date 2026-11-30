import json

from agent_platform.services.source_snapshot import build_source_snapshot
from run_local_demo import run_replay
from ui import app as dashboard


def test_snapshot_tracks_source_and_requirement_changes():
    issue = {
        "key": "KEY-1",
        "summary": "Search",
        "raw_description": "AC1. Search",
        "acceptance_criteria": ["Search"],
        "business_rules": [],
        "dependencies": [],
    }
    inputs = {"summary": "Search"}
    sections = {
        "acceptance_criteria": [{"source_number": 1, "text": "Search"}],
        "business_rules": [],
    }
    requirements = [{"id": "KEY-1-AC-001", "description": "Search"}]
    original = build_source_snapshot("RUN-20261118-110001", "KEY-1", issue, inputs, sections, requirements)
    repeat = build_source_snapshot("RUN-20261118-110002", "KEY-1", issue, inputs, sections, requirements)
    changed = build_source_snapshot(
        "RUN-20261118-110003", "KEY-1",
        {**issue, "raw_description": "AC1. Search\nAC2. Select fare"},
        inputs,
        {**sections, "acceptance_criteria": [
            *sections["acceptance_criteria"], {"source_number": 2, "text": "Select fare"}
        ]},
        [*requirements, {"id": "KEY-1-AC-002", "description": "Select fare"}],
    )
    assert original["checksums"] == repeat["checksums"]
    assert original["checksums"]["jira_issue_sha256"] != changed["checksums"]["jira_issue_sha256"]
    assert original["checksums"]["acceptance_criteria_sha256"] != changed["checksums"]["acceptance_criteria_sha256"]
    assert original["checksums"]["requirements_sha256"] != changed["checksums"]["requirements_sha256"]
    assert original["checksums"]["business_rules_sha256"] == changed["checksums"]["business_rules_sha256"]
    assert changed["comparison_status"] == "NOT_PERFORMED"


def test_replay_persists_and_serves_manual_source_snapshot(tmp_path, monkeypatch):
    run = run_replay(
        "KEY-1", "RUN-20261118-110004", tmp_path,
        story_summary="Search", acceptance_criteria=["The user can select One Way."],
    )
    path = tmp_path / run["artifacts"]["source_snapshot"]
    snapshot = json.loads(path.read_text(encoding="utf-8"))
    assert snapshot["source_kind"] == "manual"
    assert snapshot["checksums"]["jira_issue_sha256"] is None
    assert snapshot["comparison_status"] == "NOT_PERFORMED"
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()
    response = client.get(f"/run/{run['run_id']}/artifact/source_snapshot")
    assert response.status_code == 200
    assert json.loads(response.data)["checksums"] == snapshot["checksums"]
    assert b"Source snapshot and checksums" in client.get(f"/run/{run['run_id']}").data
