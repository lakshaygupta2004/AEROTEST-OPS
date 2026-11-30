from __future__ import annotations

import hashlib

from ui import app as dashboard
import run_local_demo
from run_local_demo import run_replay


def _csrf_token(client):
    client.get("/runs/new")
    with client.session_transaction() as session:
        return session["csrf_token"]


def _post(client, data):
    return client.post(
        "/runs/new",
        data={**data, "csrf_token": _csrf_token(client)},
    )


def _make_source_run(tmp_path, monkeypatch):
    def skip_agent4(run_id, root, run, **kwargs):
        return {
            "automation": run["automation"],
            "execution": run["execution"],
            "status": run["status"],
            "agent5_handoff": None,
            "agent5_execution_report": {},
            "agent5_artifact_mcp_reference": {},
            "artifacts": {},
        }

    monkeypatch.setattr(run_local_demo, "run_agent4_generalized_replay", skip_agent4)
    return run_replay(
        "KEY-123",
        "RUN-20261119-114001",
        tmp_path,
        story_summary="Flight search supports route selection",
        acceptance_criteria=["Results show the selected airports."],
        test_data={
            "KEY-123-AC-001": {
                "source": "BOM",
                "destination": "DEL",
                "steps": [
                    {
                        "action": "Search the supplied route",
                        "expected_observation": "The results show BOM and DEL",
                    }
                ],
            }
        },
    )


def _file_hashes(root):
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in root.rglob("*")
        if path.is_file()
    }


def test_default_new_run_stays_on_standard_manual_path(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    calls = []

    def create_run(story_id, **kwargs):
        calls.append((story_id, kwargs))
        return {"run_id": "RUN-20261119-114002"}

    monkeypatch.setattr(dashboard, "run_replay", create_run)
    response = _post(
        dashboard.app.test_client(),
        {
            "action": "run",
            "source_mode": "manual",
            "story_id": "KEY-123",
            "summary": "Flight search",
            "acceptance_criteria": "Results show the selected airports.",
            "test_data_json": "{}",
        },
    )

    assert response.status_code == 302
    assert calls and calls[0][0] == "KEY-123"
    assert "upstream_fixture_run_id" not in calls[0][1]
    assert "test_selection" not in calls[0][1]


def test_incremental_run_blocks_missing_or_invalid_source(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    calls = []
    monkeypatch.setattr(
        dashboard,
        "run_replay",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    client = dashboard.app.test_client()

    missing = _post(
        client,
        {"action": "run_fixture", "upstream_fixture_run_id": ""},
    )
    invalid = _post(
        client,
        {
            "action": "run_fixture",
            "upstream_fixture_run_id": "RUN-20261119-114099",
        },
    )

    assert missing.status_code == 400
    assert invalid.status_code == 400
    assert b"Select a prior run" in missing.data
    assert b"existing run" in invalid.data
    assert calls == []


def test_fixture_plan_and_selected_agent5_scope_reach_new_replay_without_mutating_source(
    tmp_path,
    monkeypatch,
):
    source = _make_source_run(tmp_path, monkeypatch)
    source_root = tmp_path / "runs" / source["run_id"]
    before = _file_hashes(source_root)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    source_context = dashboard._fixture_source_context(source["run_id"])
    case_id = source_context["case_ids"][0]
    calls = []

    def start_new_run(story_id, **kwargs):
        calls.append((story_id, kwargs))
        return {"run_id": "RUN-20261119-114003"}

    monkeypatch.setattr(dashboard, "run_replay", start_new_run)
    client = dashboard.app.test_client()
    data = {
        "upstream_fixture_run_id": source["run_id"],
        "agent5_suite": "SELECTED",
        "agent5_test_case_ids": case_id,
    }
    preview = _post(client, {**data, "action": "preview_fixture"})
    started = _post(client, {**data, "action": "run_fixture"})

    assert preview.status_code == 200
    assert b"Dependency plan" in preview.data
    assert b"Agent 4:" in preview.data
    assert b"Agent 5:" in preview.data
    assert started.status_code == 302
    assert calls[0][0] == "KEY-123"
    assert calls[0][1]["upstream_fixture_run_id"] == source["run_id"]
    assert calls[0][1]["test_selection"] == {
        "suite": "SELECTED",
        "test_case_ids": [case_id],
        "requirement_ids": [],
        "defect_ids": [],
        "dependency_ids": [],
        "priorities": [],
        "tag_expression": None,
    }
    assert calls[0][1]["output_root"] == tmp_path
    assert _file_hashes(source_root) == before
