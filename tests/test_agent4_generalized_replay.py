import json
import zipfile
import sqlite3
from pathlib import Path

import pytest

import run_local_demo
from agent_platform.mcp_servers import artifact_mcp_server
from agent_platform.services.rtm_service import RTMService
from support_agent3 import FIXTURE_RUN_ID, create_agent3_fixture
from ui import app as dashboard


def test_standard_run_executes_generalized_agent4_after_persisting_agents_1_to_3(
    tmp_path, monkeypatch
):
    fixture = create_agent3_fixture(tmp_path)
    fixture_root = tmp_path / "runs" / FIXTURE_RUN_ID
    fixture_run_bytes = (fixture_root / "run.json").read_bytes()
    fixture_store_bytes = (
        fixture_root / "agent4" / "upstream-artifacts.sqlite3"
    ).read_bytes()
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")
    original_pipeline = run_local_demo.run_agent4_generalized_replay
    invocation_order = []

    def observe_persisted_inputs(run_id, root, run, **kwargs):
        run_root = Path(root) / "runs" / run_id
        assert (run_root / "run.json").is_file()
        assert (run_root / "agent4" / "upstream-artifacts.sqlite3").is_file()
        persisted = json.loads((run_root / "run.json").read_text(encoding="utf-8"))
        assert persisted["automation"]["intake"]["input_artifacts"]
        invocation_order.append("agent4-after-agent3-persistence")
        return original_pipeline(run_id, root, run, **kwargs)

    monkeypatch.setattr(
        run_local_demo, "run_agent4_generalized_replay", observe_persisted_inputs
    )
    run = run_local_demo.run_replay(
        "KEY-1",
        "RUN-20261119-151001",
        tmp_path,
        upstream_fixture_run_id=FIXTURE_RUN_ID,
    )

    assert invocation_order == ["agent4-after-agent3-persistence"]
    assert [case["id"] for case in run["cases"]] == [case["id"] for case in fixture["cases"]]
    assert run["automation"]["intake"]["candidate_count"] == 3
    assert run["automation"]["intake"]["excluded_count"] == 4
    assert run["automation"]["implemented_case_ids"] == [
        "KEY-1-TC-004", "KEY-1-TC-005", "KEY-1-TC-006",
    ]
    assert run["automation"]["planning_status"] == "PLAN_READY_WITH_EXCLUSIONS"
    assert run["automation"]["package_status"] == "REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED"
    assert run["agent5_handoff"]["status"] == "AWAITING_REPLAY_EXECUTION"
    assert run["execution"]["execution_mode"] == "REPLAY_BROWSER_MOCK"
    assert run["execution"]["status"] == "PASSED"
    assert run["execution"]["exit_code"] == 0
    assert len(run["execution"]["results"]) == 3
    assert run["status"] == "COMPLETED_WITH_WARNINGS"
    assert run["artifacts"]["agent4_plan_zip"]
    assert run["artifacts"]["agent4_executable_zip"]
    assert run["artifacts"]["agent_workbook"]
    assert Path(tmp_path / run["artifacts"]["rtm"]).is_file()
    with zipfile.ZipFile(tmp_path / run["artifacts"]["agent4_plan_zip"]) as archive:
        members = set(archive.namelist()) - {"SHA256-MANIFEST.json"}
        classification = json.loads(archive.read("PACKAGE_CLASSIFICATION.json"))
        assert members == {"automation-plan.md", "PACKAGE_CLASSIFICATION.json"}
        assert classification["package_type"] == "NON_EXECUTABLE_PLAN"
        assert classification["executable"] is False
        assert "Non-executable" in archive.read("automation-plan.md").decode()
    assert (fixture_root / "run.json").read_bytes() == fixture_run_bytes
    assert (
        fixture_root / "agent4" / "upstream-artifacts.sqlite3"
    ).read_bytes() == fixture_store_bytes


def test_recovery_endpoint_resumes_pending_run_once(tmp_path, monkeypatch):
    create_agent3_fixture(tmp_path)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    original_pipeline = run_local_demo.run_agent4_generalized_replay

    def interrupted(*args, **kwargs):
        raise RuntimeError("simulated stop after Agent 3 persistence")

    monkeypatch.setattr(run_local_demo, "run_agent4_generalized_replay", interrupted)
    with pytest.raises(RuntimeError, match="simulated stop"):
        run_local_demo.run_replay(
            "KEY-1",
            "RUN-20261119-151002",
            tmp_path,
            upstream_fixture_run_id=FIXTURE_RUN_ID,
        )

    pending_path = tmp_path / "runs" / "RUN-20261119-151002" / "run.json"
    pending = json.loads(pending_path.read_text(encoding="utf-8"))
    assert pending["status"] == "AUTOMATION_PLAN_PENDING"
    assert pending["automation"]["planning_status"] == "AUTOMATION_PLAN_PENDING"
    client = dashboard.app.test_client()
    detail = client.get("/run/RUN-20261119-151002")
    assert detail.status_code == 200
    assert b"Run / Resume Agent 4" in detail.data

    monkeypatch.setattr(run_local_demo, "run_agent4_generalized_replay", original_pipeline)
    with client.session_transaction() as session:
        token = session["csrf_token"]
    response = client.post("/run/RUN-20261119-151002/resume-agent4",
                           data={"csrf_token": token}, follow_redirects=True)
    assert response.status_code == 200
    completed = json.loads(pending_path.read_text(encoding="utf-8"))
    assert completed["status"] == "COMPLETED_WITH_WARNINGS"
    execution_bytes = (
        tmp_path / completed["artifacts"]["execution_summary"]
    ).read_bytes()
    reference = completed["agent5_artifact_mcp_reference"]
    with sqlite3.connect(tmp_path / "artifact-mcp.db") as connection:
        initial_count = connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]

    def no_second_execution(*args, **kwargs):
        raise AssertionError("Completed Agent 5 execution must not be repeated.")

    monkeypatch.setattr(run_local_demo, "run_agent4_generalized_replay", no_second_execution)
    resumed_again = run_local_demo.resume_agent4("RUN-20261119-151002", tmp_path)
    with sqlite3.connect(tmp_path / "artifact-mcp.db") as connection:
        final_count = connection.execute("SELECT COUNT(*) FROM artifacts").fetchone()[0]
    assert resumed_again["agent5_artifact_mcp_reference"] == reference
    assert (tmp_path / resumed_again["artifacts"]["execution_summary"]).read_bytes() == execution_bytes
    assert final_count == initial_count == 1
    assert client.get("/run/RUN-20261119-151002").status_code == 200
    assert b"Run / Resume Agent 4" not in client.get("/run/RUN-20261119-151002").data


def test_rtm_separates_unique_candidates_and_marks_empty_evidence_not_applicable(
    tmp_path, monkeypatch
):
    requirements = [
        {"id": "KEY-1-AC-001", "requirement_type": "AC", "description": "First"},
        {"id": "KEY-1-AC-002", "requirement_type": "AC", "description": "Second"},
        {"id": "KEY-1-AC-003", "requirement_type": "AC", "description": "Clarified"},
    ]
    scenarios = [
        {"id": "KEY-1-TS-001", "requirement_ids": ["KEY-1-AC-001", "KEY-1-AC-002"]},
        {"id": "KEY-1-TS-002", "requirement_ids": ["KEY-1-AC-003"]},
    ]
    cases = [
        {
            "id": "KEY-1-TC-001",
            "requirement_ids": ["KEY-1-AC-001", "KEY-1-AC-002"],
            "status": "Ready",
            "automation_candidate": True,
        },
        {
            "id": "KEY-1-TC-002",
            "requirement_ids": ["KEY-1-AC-003"],
            "status": "Ready",
            "automation_candidate": True,
            "clarification": "Clarify the expected result.",
        },
    ]
    rtm_path = RTMService().generate(
        "RUN-20261119-151003",
        tmp_path / "runs",
        requirements,
        scenarios,
        cases,
        automation={
            "implemented_case_ids": ["KEY-1-TC-001"],
            "intake": {
                "cases": [
                    {"test_case_id": "KEY-1-TC-001", "status": "CANDIDATE_REQUIRES_REVIEW"},
                    {
                        "test_case_id": "KEY-1-TC-002",
                        "status": "EXCLUDED",
                        "reasons": [{"code": "A4-EXC-001"}],
                    },
                ]
            },
        },
        execution={"results": [], "evidence_case_ids": []},
    )
    rtm = json.loads(rtm_path.read_text(encoding="utf-8"))

    assert rtm["summary"]["candidate_test_cases"] == 1
    assert rtm["summary"]["metrics"]["automation_candidate_coverage"]["numerator"] == 2
    assert [row["coverage_status"] for row in rtm["rows"]] == [
        "COVERED_NOT_EXECUTED",
        "COVERED_NOT_EXECUTED",
        "MAPPED_NEEDS_CLARIFICATION",
    ]
    assert rtm["summary"]["metrics"]["evidence_completeness"] == {
        "numerator": 0,
        "denominator": 0,
        "percent": None,
        "status": "NOT_APPLICABLE",
    }
    run_root = tmp_path / "runs" / "RUN-20261119-151003"
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "run.json").write_text(json.dumps({
        "run_id": "RUN-20261119-151003",
        "story_id": "KEY-1",
        "mode": "replay",
        "status": "AUTOMATION_PLAN_PENDING",
        "created_at": "2026-11-18T15:10:03+05:30",
        "requirements": requirements,
        "scenarios": scenarios,
        "cases": cases,
        "automation": {
            "intake": {"candidate_count": 1, "excluded_count": 1},
            "planning_status": "AUTOMATION_PLAN_PENDING",
            "eligibility_status": "ELIGIBLE_WITH_EXCLUSIONS",
            "quality_gate_status": "NOT_ASSESSED",
            "package_status": "NO_PACKAGE",
        },
        "execution": {"status": "NOT_STARTED", "execution_mode": "NOT_STARTED"},
        "artifacts": {},
    }), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    page = dashboard.app.test_client().get("/run/RUN-20261119-151003")
    assert page.status_code == 200
    assert b"N/A" in page.data
    assert b"NOT_APPLICABLE" in page.data
