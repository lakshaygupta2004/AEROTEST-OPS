import json

from agent_platform.models import Requirement, Scenario
from agent_platform.agents.execution_agent import ExecutionAgent
from agent_platform.services.rtm_service import RTMService
from run_local_demo import run_replay
from ui import app as dashboard


def test_model_usage_smoke():
    req = Requirement(
        id="REQ-1",
        requirement_type="FR",
        description="Air search should show a valid result set",
        source="Story",
    )
    scenario = Scenario(
        id="SCN-1",
        kind="Functional",
        name="Search flights with valid inputs",
        description="Verify search flow returns a valid response",
        requirement_ids=[req.id],
    )

    assert req.id == "REQ-1"
    assert scenario.requirement_ids == ["REQ-1"]


def test_replay_persists_run_summary_and_traceability(tmp_path):
    result = run_replay("KEY-1", "RUN-20261117-105201", tmp_path)
    run_dir = tmp_path / "runs" / result["run_id"]
    run_data = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    report = json.loads((run_dir / "reports" / "executive-summary.json").read_text(encoding="utf-8"))
    rtm = json.loads((run_dir / "reports" / "rtm.json").read_text(encoding="utf-8"))

    assert run_data["story_id"] == "KEY-1"
    assert run_data["execution"]["log_path"] == f"runs/{result['run_id']}/execution.log"
    assert (run_dir / "execution.log").is_file()
    assert run_data["artifacts"]["rtm"] == f"runs/{result['run_id']}/reports/rtm.json"
    assert report["summary"]["test_case_count"] == len(result["cases"])
    assert rtm["summary"]["requirements"] == len(result["requirements"])
    assert rtm["summary"]["covered_requirements"] == len(result["requirements"])
    assert rtm["summary"]["coverage_percent"] == 100.0
    assert len(rtm["rows"]) == len(result["requirements"])


def test_preview_does_not_make_agent_five_eligible(tmp_path, monkeypatch):
    def forbidden_execution(*args, **kwargs):
        raise AssertionError("Agent 5 must not be called for an unapproved preview")

    monkeypatch.setattr(ExecutionAgent, "run", forbidden_execution)
    result = run_replay("KEY-1", "RUN-20261118-110001", tmp_path)
    assert result["status"] == "NOT_ELIGIBLE"
    assert result["automation"]["package_status"] == "NO_PACKAGE"
    assert result["automation"]["planning_status"] == "NOT_STARTED"
    assert result["automation"]["auto_approval_status"] == "NOT_EVALUATED"
    assert result["execution"]["status"] == "NOT_ELIGIBLE"
    assert result["report"]["status"] == "PARTIAL"
    assert "No structurally possible" in result["execution"]["defect_assessment"]


def test_rtm_separates_traceability_design_execution_and_evidence(tmp_path):
    requirements = [
        {"id": "REQ-1", "requirement_type": "AC", "description": "Valid search"},
        {"id": "REQ-2", "requirement_type": "AC", "description": "Blocked behavior"},
        {"id": "REQ-3", "requirement_type": "AC", "description": "Unmapped behavior"},
    ]
    scenarios = [
        {"id": "SCN-1", "requirement_ids": ["REQ-1"]},
        {"id": "SCN-2", "requirement_ids": ["REQ-2"]},
    ]
    cases = [
        {
            "id": "TC-1",
            "requirement_ids": ["REQ-1"],
            "status": "Ready",
            "automation_candidate": True,
        },
        {
            "id": "TC-2",
            "requirement_ids": ["REQ-2"],
            "status": "Blocked",
            "automation_candidate": False,
        },
    ]
    path = RTMService().generate(
        "RUN-20261117-105203",
        tmp_path,
        requirements,
        scenarios,
        cases,
        automation={
            "implemented_case_ids": ["TC-1"],
            "intake": {
                "cases": [
                    {"test_case_id": "TC-1", "status": "CANDIDATE_REQUIRES_REVIEW"},
                    {"test_case_id": "TC-2", "status": "EXCLUDED", "reasons": [{"code": "A4-EXC-003"}]},
                ]
            },
        },
        execution={
            "results": [{"test_case_id": "TC-1", "status": "PASS"}],
            "evidence_case_ids": ["TC-1"],
        },
    )
    rtm = json.loads(path.read_text(encoding="utf-8"))
    metrics = rtm["summary"]["metrics"]

    assert [row["coverage_status"] for row in rtm["rows"]] == [
        "COVERED_EXECUTED_PASS",
        "MAPPED_BLOCKED",
        "UNMAPPED",
    ]
    assert [row["mapping_covered"] for row in rtm["rows"]] == [True, True, False]
    assert [row["executable_design_covered"] for row in rtm["rows"]] == [True, False, False]
    assert metrics["mapping_coverage"] == {
        "numerator": 2,
        "denominator": 3,
        "percent": 66.7,
    }
    for metric_name in (
        "executable_design_coverage",
        "automation_candidate_coverage",
        "automation_implementation_coverage",
        "execution_coverage",
        "pass_coverage",
    ):
        assert metrics[metric_name] == {
            "numerator": 1,
            "denominator": 3,
            "percent": 33.3,
        }
    assert metrics["evidence_completeness"] == {
        "numerator": 1,
        "denominator": 1,
        "percent": 100.0,
    }


def test_dashboard_reads_persisted_runs_and_rejects_invalid_run_id(tmp_path, monkeypatch):
    result = run_replay("KEY-1", "RUN-20261117-105202", tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    home = client.get("/")
    detail = client.get(f"/run/{result['run_id']}")
    reports = client.get("/reports")

    assert home.status_code == 200
    assert result["run_id"].encode() in home.data
    assert b'<table id="runs-table" role="table">' in home.data
    assert b'data-label="Run ID"' in home.data
    assert b'data-label="Created"' in home.data
    assert detail.status_code == 200
    assert b"Traceability" in detail.data
    assert reports.status_code == 200
    assert b"Executive summary" in reports.data
    assert b"Traceability matrix" in reports.data
    assert client.get("/run/../../outside").status_code == 404
