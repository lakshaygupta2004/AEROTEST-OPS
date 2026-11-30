import hashlib
import json
from pathlib import Path

import pytest

from ui import app as dashboard


RUN_ID = "RUN-20261118-144348"


def _write_run(tmp_path: Path, *, run_id: str = RUN_ID, artifacts=None):
    run_root = tmp_path / "runs" / run_id
    (run_root / "reports").mkdir(parents=True)
    artifact_map = {
        "run": f"runs/{run_id}/run.json",
        "requirements": f"runs/{run_id}/requirements.json",
        "scenarios": f"runs/{run_id}/scenarios.json",
        "test_cases": f"runs/{run_id}/test-cases.json",
        "automation_intake": f"runs/{run_id}/automation-intake.json",
    }
    for name in (
        "requirements.json", "scenarios.json", "test-cases.json",
        "automation-intake.json",
    ):
        (run_root / name).write_text("{}", encoding="utf-8")
    for key, name in (artifacts or {}).items():
        file_path = run_root / name
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text("fixture artifact", encoding="utf-8")
        artifact_map[key] = f"runs/{run_id}/{name}"
    run = {
        "run_id": run_id,
        "story_id": "KEY-1",
        "mode": "replay",
        "created_at": "2026-11-18T14:43:48+05:30",
        "requirement_summary": "One-way flight search",
        "requirements": [{"requirement_id": "KEY-1-AC-001"}],
        "scenarios": [{"id": "KEY-1-TS-FUNC-001", "kind": "Functional"}],
        "cases": [
            {"id": "KEY-1-TC-001", "status": "Ready"},
            {"id": "KEY-1-TC-002", "status": "Blocked"},
        ],
        "automation": {
            "planning_status": "NOT_STARTED",
            "package_status": "NO_PACKAGE",
            "eligibility_status": "NOT_ASSESSED",
            "locator_status": "NOT_STARTED",
            "compileall_status": "NOT_RUN",
            "pytest_collection_status": "NOT_RUN",
            "quality_gate_status": "NOT_ASSESSED",
            "auto_approval_status": "NOT_EVALUATED",
            "agent5_handoff_status": "NOT_CREATED",
            "generated_test_count": 0,
            "intake": {
                "candidate_count": 1,
                "excluded_count": 1,
                "cases": [
                    {"test_case_id": "KEY-1-TC-001", "status": "CANDIDATE_REQUIRES_REVIEW", "reasons": []},
                    {"test_case_id": "KEY-1-TC-002", "status": "EXCLUDED", "reasons": [
                        {"code": "A4-EXC-001", "reason": "An unresolved clarification is recorded.", "required_action": "Resolve it."}
                    ]},
                ],
            },
        },
        "execution": {
            "status": "NOT_ELIGIBLE",
            "browser": "chrome",
            "defects": [],
        },
        "report": {"status": "NOT_STARTED", "summary": ""},
        "status": "AUTOMATION_PLAN_NOT_CREATED",
        "artifacts": artifact_map,
    }
    (run_root / "run.json").write_text(json.dumps(run), encoding="utf-8")
    rtm = {
        "run_id": run_id,
        "summary": {
            "requirements": 1,
            "candidate_test_cases": 1,
            "requirements_covered_by_candidates": 1,
            "metrics": {
                "mapping_coverage": {"numerator": 1, "denominator": 1, "percent": 100.0},
                "evidence_completeness": {"numerator": 0, "denominator": 0, "percent": 0.0},
            },
        },
        "rows": [{
            "requirement_id": "KEY-1-AC-001",
            "description": "A mapped requirement",
            "scenario_ids": ["KEY-1-TS-FUNC-001"],
            "test_case_ids": ["KEY-1-TC-002"],
            "coverage_status": "COVERED_NOT_AUTOMATED",
            "execution_statuses": {},
            "execution_evidence": {},
        }],
    }
    (run_root / "reports" / "rtm.json").write_text(json.dumps(rtm), encoding="utf-8")
    return run_root


@pytest.mark.parametrize("mode,live,executed,expected", [
    ("LIVE_BROWSER", True, True, "LIVE"),
    ("REPLAY_BROWSER_MOCK", False, True, "REPLAY"),
    ("LIVE_BROWSER", False, True, "NOT_RECORDED"),
    ("LIVE_BROWSER", True, False, "NOT_RECORDED"),
])
def test_rtm_classifies_path_evidence_without_relabelling_history(tmp_path, monkeypatch, mode, live, executed, expected):
    root = _write_run(tmp_path)
    run = json.loads((root / "run.json").read_text())
    run["execution"].update(execution_mode=mode, live_execution=live,
                            results=[{"test_case_id": "KEY-1-TC-001", "status": "PASS"}] if executed else [])
    (root / "run.json").write_text(json.dumps(run))
    rtm_path = root / "reports" / "rtm.json"
    rtm = json.loads(rtm_path.read_text())
    rtm["rows"][0].update(test_case_ids=["KEY-1-TC-001"], execution_statuses={"KEY-1-TC-001": "PASS"},
                          execution_evidence={"junit_xml": f"runs/{RUN_ID}/junit.xml",
                                              "discovery": {"classification": "DISCOVERY_EVIDENCE", "path": "discovery.json"}})
    rtm_path.write_text(json.dumps(rtm))
    before = rtm_path.read_bytes()
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    response = dashboard.app.test_client().get(f"/run/{RUN_ID}/rtm?evidence_classification={expected}")
    assert response.status_code == 200
    assert b"A mapped requirement" in response.data
    assert f'value="{expected}"'.encode() in response.data
    assert b"DISCOVERY_EVIDENCE" in response.data
    assert b"SYNTHETIC" not in response.data
    assert rtm_path.read_bytes() == before


def test_all_run_stage_routes_and_navigation_render_pending_states(tmp_path, monkeypatch):
    run_root = _write_run(tmp_path)
    recoverable_id = "RUN-20261119-000001"
    _write_run(tmp_path, run_id=recoverable_id)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()
    historical_bytes = (run_root / "run.json").read_bytes()

    routes = ("automation", "execution", "reports", "rtm", "evidence", "defects")
    for route in routes:
        assert client.get(f"/run/{RUN_ID}/{route}").status_code == 200
        assert client.get(f"/run/RUN-20261118-999999/{route}").status_code == 404

    overview = client.get(f"/run/{RUN_ID}")
    assert overview.status_code == 200
    assert overview.data.count(b'class="pipeline-card-link"') == 6
    for entry in ("04", "05", "06", "07", "08", "09"):
        assert f">{entry}</span>".encode() in overview.data
    for name in (b"Automation", b"Execution", b"Reports", b"RTM", b"Evidence", b"Defects"):
        assert name in overview.data

    automation = client.get(f"/run/{RUN_ID}/automation")
    execution = client.get(f"/run/{RUN_ID}/execution")
    assert b"AUTOMATION_PLAN_PENDING" in automation.data
    assert b"WAITING_FOR_AGENT4_PACKAGE" in execution.data
    assert b"Run / Resume Agent 4" not in automation.data
    assert b"Run / Resume Agent 4" in client.get(
        f"/run/{recoverable_id}/automation"
    ).data

    reports = client.get(f"/run/{RUN_ID}/reports")
    assert b"N/A" in reports.data
    assert b"0.0% 0 / 0" not in reports.data
    rtm = client.get(f"/run/{RUN_ID}/rtm")
    assert b"MAPPED_BLOCKED" in rtm.data
    for label in (
        b"Requirement", b"Scenario Kind", b"Test Case status", b"Automation status",
        b"Execution status", b"Evidence classification", b"Defect status",
    ):
        assert label in rtm.data

    evidence = client.get(f"/run/{RUN_ID}/evidence")
    assert b"DISCOVERY_EVIDENCE" not in evidence.data
    defects = client.get(f"/run/{RUN_ID}/defects")
    assert b"No defects awaiting human review" in defects.data
    assert b"No reviewed defects yet" in defects.data
    assert (run_root / "run.json").read_bytes() == historical_bytes


def test_artifact_links_require_existing_files_and_evidence_is_classified(tmp_path, monkeypatch):
    artifacts = {
        "agent4_plan": "agent4/plan.json",
        "locator_discovery": "agent4/locator-discovery.json",
        "locator_evidence_screenshot": "agent4/discovery.png",
    }
    _write_run(tmp_path, artifacts=artifacts)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    automation = client.get(f"/run/{RUN_ID}/automation")
    assert b"View Plan" in automation.data
    assert b"Download Plan ZIP" not in automation.data
    assert client.get(f"/run/{RUN_ID}/artifact/agent4_plan").status_code == 200
    assert client.get(f"/run/{RUN_ID}/artifact/agent4_plan_zip").status_code == 404
    evidence = client.get(f"/run/{RUN_ID}/evidence")
    assert b"DISCOVERY_EVIDENCE" in evidence.data
    assert b"LIVE" not in evidence.data


def test_priority_metadata_is_visible_in_case_automation_and_report_previews(
    tmp_path, monkeypatch,
):
    run_root = _write_run(tmp_path)
    run_path = run_root / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["cases"][0].update({
        "priority": "P2",
        "priority_reason": "Supporting flow for the primary journey.",
        "priority_source": "BUSINESS_CRITICALITY_POLICY",
        "primary_testing_type": "FUNCTIONAL",
        "secondary_testing_types": ["UI", "REGRESSION"],
    })
    run["cases"][1].update({
        "priority": "P1",
        "priority_reason": "Core user journey.",
        "priority_source": "ACCEPTANCE_CRITERIA",
    })
    run_path.write_text(json.dumps(run), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    cases = client.get(f"/run/{RUN_ID}/test-cases")
    automation = client.get(f"/run/{RUN_ID}/automation")
    reports = client.get(f"/run/{RUN_ID}/reports")

    for response in (cases, automation, reports):
        assert response.status_code == 200
        assert b"Supporting flow for the primary journey." in response.data
        assert b"BUSINESS_CRITICALITY_POLICY" in response.data
        assert b"FUNCTIONAL" in response.data
        assert b"UI, REGRESSION" in response.data
    for response in (automation, reports):
        assert b"P1 cases" in response.data
        assert b"P2 cases" in response.data
        assert b"UNASSIGNED cases" in response.data
        assert b"1</dd>" in response.data


def test_generated_scripts_are_viewable_and_terminal_output_is_redacted(tmp_path, monkeypatch):
    root = _write_run(tmp_path, artifacts={
        "agent4_project": "agent4/python-working-copy",
        "console_output": "agent5/console.log",
    })
    run_path = root / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["automation"]["intake"]["cases"][1]["reasons"] = []
    run_path.write_text(json.dumps(run), encoding="utf-8")
    project_dir = root / "agent4" / "python-working-copy"
    project_dir.unlink()
    (project_dir / "tests").mkdir(parents=True)
    (project_dir / "tests" / "test_sample.py").write_text(
        'def test_sample():\n    assert True\n', encoding="utf-8"
    )
    (root / "agent5" / "console.log").write_text(
        "pytest started\napi_key=local-secret-value\n"
        "Authorization: Bearer private-auth-token\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    automation = client.get(f"/run/{RUN_ID}/automation")
    reports = client.get(f"/run/{RUN_ID}/reports")
    script = client.get(
        f"/run/{RUN_ID}/automation/script?path=tests%2Ftest_sample.py"
    )
    traversal = client.get(
        f"/run/{RUN_ID}/automation/script?path=..%2F..%2Foutside.py"
    )
    execution = client.get(f"/run/{RUN_ID}/execution")

    assert b"test_sample.py" in automation.data
    assert b"UNRECORDED" in automation.data
    assert b"Agent 4 did not persist an eligibility reason" in reports.data
    assert script.status_code == 200
    assert b"assert True" in script.data
    assert traversal.status_code == 404
    assert b"pytest started" in execution.data
    assert b"[REDACTED]" in execution.data
    assert b"local-secret-value" not in execution.data
    assert b"private-auth-token" not in execution.data


def test_global_navigation_pages_list_runs(tmp_path, monkeypatch):
    _write_run(tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    for path in (
        "/runs", "/pipeline-runs", "/automation-lab", "/execution-center",
        "/evidence-vault", "/traceability", "/defects",
    ):
        response = client.get(path)
        assert response.status_code == 200
        assert RUN_ID.encode() in response.data


def test_report_and_evidence_show_replay_status_metrics_and_metadata(tmp_path, monkeypatch):
    root = _write_run(tmp_path, artifacts={
        "pytest_html": "agent5/reports/pytest.html",
        "evidence_manifest": "agent5/reports/evidence-manifest.json",
        "locator_evidence_screenshot": "agent4/discovery.png",
    })
    run_path = root / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["automation"].update({
        "planning_status": "PLAN_READY_WITH_EXCLUSIONS",
        "auto_approval_status": "AUTO_APPROVED_REPLAY_PACKAGE",
        "package_status": "REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED",
        "agent5_handoff_status": "REPLAY_EXECUTION_COMPLETED",
        "generated_test_count": 1,
        "implemented_case_ids": ["KEY-1-TC-001"],
        "locator_verification_mode": "VERIFIED_REPLAY_FIXTURE",
    })
    run["execution"].update({
        "status": "PASSED", "execution_mode": "REPLAY_BROWSER_MOCK",
        "live_execution": False,
        "results": [{"test_case_id": "KEY-1-TC-001", "status": "PASS"}],
    })
    run["report"]["status"] = "PARTIAL"
    run_path.write_text(json.dumps(run), encoding="utf-8")
    manifest_path = root / "agent5" / "reports" / "evidence-manifest.json"
    manifest_path.write_text(json.dumps({
        "case_ids": ["KEY-1-TC-001"],
        "files": {"agent5/reports/pytest.html": "recorded"},
    }), encoding="utf-8")
    rtm_path = root / "reports" / "rtm.json"
    rtm = json.loads(rtm_path.read_text(encoding="utf-8"))
    rtm["summary"]["metrics"]["automation_candidate_coverage"] = {
        "numerator": 1, "denominator": 1, "percent": 100.0,
    }
    rtm["summary"]["metrics"]["evidence_completeness"] = {
        "numerator": 1, "denominator": 1, "percent": 100.0,
    }
    rtm_path.write_text(json.dumps(rtm), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    reports = client.get(f"/run/{RUN_ID}/reports")
    assert reports.status_code == 200
    for text in (
        b"Unique candidate test cases", b"1 / 2",
        b"Requirements covered by candidate cases", b"1 / 1",
        b"Evidence artifacts", b"Executed cases with required evidence",
        b"AUTO_APPROVED_REPLAY_PACKAGE", b"REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED",
        b"REPLAY_EXECUTION_COMPLETED", b"A4-EXC-001",
        b"An unresolved clarification is recorded.", b"Resolve it.",
        b"REPLAY / OFFLINE",
    ):
        assert text in reports.data
    overview = client.get(f"/run/{RUN_ID}")
    for text in (
        b"Plan ready, 1 excluded",
        b"Replay locators verified",
        b"Auto-approved for replay",
        b"Replay package validated",
        b"Replay completed",
        b"Replay browser",
        b'title="REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED"',
        b'title="REPLAY_BROWSER_MOCK"',
        b"1 of 2 cases implemented and replay-executed",
        b"1 case excluded by Agent 4",
        b"An unresolved clarification is recorded.",
        b"Resolve it.",
    ):
        assert text in overview.data
    for route in ("automation", "execution", "reports"):
        page = client.get(f"/run/{RUN_ID}/{route}")
        assert RUN_ID.encode() in page.data
        assert b"KEY-1" in page.data
        assert b"Evidence classification" in page.data
        assert b"REPLAY" in page.data

    page = client.get(f"/run/{RUN_ID}/evidence?classification=REPLAY&test_case_id=KEY-1-TC-001&agent=Agent+5")
    assert page.status_code == 200
    assert b"Agent 5 pytest HTML report" in page.data
    assert b'<span class="evidence-classification">DISCOVERY_EVIDENCE</span>' not in page.data
    assert b"SHA-256" in page.data
    digest = hashlib.sha256((root / "agent5" / "reports" / "pytest.html").read_bytes()).hexdigest()
    assert digest.encode() in page.data
    download = client.get(f"/run/{RUN_ID}/artifact/pytest_html")
    assert download.headers["X-Evidence-Classification"] == "REPLAY"
    assert download.headers["X-Evidence-SHA256"] == digest


def test_live_agent_classifications_and_zero_exclusion_copy_are_accurate(
    tmp_path, monkeypatch,
):
    root = _write_run(tmp_path, artifacts={
        "agent5_execution_report": "agent5/live-execution-report.json",
    })
    run_path = root / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["agent_evidence_classification"] = {
        "agent1": "REPLAY",
        "agent2": "REPLAY",
        "agent3": "REPLAY",
        "agent4": "LIVE",
        "agent5": "LIVE",
        "agent6": "LIVE",
    }
    run["automation"]["intake"].update({
        "excluded_count": 0,
        "cases": [
            {"test_case_id": "KEY-1-TC-001", "status": "CANDIDATE_REQUIRES_REVIEW", "reasons": []},
            {"test_case_id": "KEY-1-TC-002", "status": "CANDIDATE_REQUIRES_REVIEW", "reasons": []},
        ],
    })
    run["execution"].update({
        "status": "PASSED",
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "results": [{"test_case_id": "KEY-1-TC-001", "status": "PASS"}],
    })
    run["report"].update({
        "status": "PARTIAL",
        "evidence_classification": "MIXED",
        "summary": (
            "Partial coverage: public one-way search only; filters and fares "
            "were not executed."
        ),
    })
    run_path.write_text(json.dumps(run), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    overview = client.get(f"/run/{RUN_ID}")
    assert overview.status_code == 200
    for label in (b"REPLAY", b"LIVE"):
        assert label in overview.data
    assert b"Recorded scope:" in overview.data
    assert b"public one-way search only" in overview.data
    assert b"One-way flight search" not in overview.data
    assert b"No cases were excluded by Agent 4." in overview.data
    assert b"Agent 4 did not persist reasons" not in overview.data
    assert b"Agent 5 Live Execution Report" in overview.data
    assert b"MIXED" in overview.data

    reports = client.get(f"/run/{RUN_ID}/reports")
    assert reports.status_code == 200
    assert b"Agent 5 live execution report" in reports.data
    assert b"No cases were excluded from Agent 4." in reports.data
    assert b"reason not recorded" not in reports.data

    workspace = client.get("/runs")
    assert workspace.status_code == 200
    assert b"Recorded scope: Partial coverage: public one-way search only" in workspace.data
    assert b"One-way flight search" not in workspace.data
    home = client.get("/")
    assert b"Evidence" in home.data
    assert b"MIXED" in home.data


def test_run_workspace_does_not_render_live_requirement_title_as_execution_scope(
    tmp_path, monkeypatch,
):
    root = _write_run(tmp_path)
    run_path = root / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))
    run["requirement_summary"] = (
        "Live end-to-end search, fare, login, and booking validation"
    )
    run["report"]["summary"] = "Replay-safe report generated; execution not started."
    run_path.write_text(json.dumps(run), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")

    response = dashboard.app.test_client().get("/runs")

    assert response.status_code == 200
    assert b"Replay-safe report generated; execution not started." in response.data
    assert b"Live end-to-end search, fare, login, and booking validation" not in response.data


def test_skip_link_targets_focusable_main_content():
    response = dashboard.app.test_client().get("/")

    assert response.status_code == 200
    assert b'href="#main-content">Skip to main content</a>' in response.data
    assert b'<main class="container" id="main-content" tabindex="-1">' in response.data


def test_rtm_filters_use_csp_compatible_external_script(tmp_path, monkeypatch):
    _write_run(tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    filtered = client.get(
        f"/run/{RUN_ID}/rtm?automation_status=COVERED_NOT_AUTOMATED"
    )
    assert filtered.status_code == 200
    assert b"rtm_filters.js" in filtered.data
    assert b"onchange=" not in filtered.data
    assert b"KEY-1-AC-001" in filtered.data

    empty = client.get(
        f"/run/{RUN_ID}/rtm?automation_status=COVERED_EXECUTED_PASS"
    )
    assert empty.status_code == 200
    assert b"No matching traceability rows" in empty.data
