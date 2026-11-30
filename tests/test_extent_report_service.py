from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from agent_platform.services.extent_report_service import ExtentReportService
from ui import app as dashboard


RUN_ID = "RUN-20250101-010101"


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _fixture_run(root: Path) -> tuple[dict, dict]:
    run_root = root / "runs" / RUN_ID
    report_dir = run_root / "agent5" / "live-reports"
    report_dir.mkdir(parents=True)
    template_dir = root / "ui" / "templates"
    template_dir.mkdir(parents=True)
    repository_template = Path(__file__).resolve().parents[1] / "ui" / "templates" / "extent_report.html"
    shutil.copyfile(repository_template, template_dir / "extent_report.html")

    summary_path = report_dir / "execution-summary.json"
    summary_path.write_text(json.dumps({
        "run_id": RUN_ID,
        "execution_mode": "REPLAY_BROWSER_MOCK",
        "live_execution": False,
        "status": "PASSED",
        "exit_code": 0,
        "evidence_classification": "REPLAY",
        "test_case_results": [{
            "test_case_id": "KEY-1-TC-001",
            "pytest_node_id": "tests/test_search.py::test_search",
            "status": "PASS",
        }],
    }), encoding="utf-8")
    junit_path = report_dir / "junit.xml"
    junit_path.write_text(
        '<testsuite tests="1"><testcase classname="tests.test_search" name="test_search" time="0.2"/></testsuite>',
        encoding="utf-8",
    )
    manifest_path = report_dir / "evidence-manifest.json"
    manifest_path.write_text(json.dumps({
        "run_id": RUN_ID,
        "evidence_classification": "REPLAY",
        "files": {
            "agent5/live-reports/execution-summary.json": _digest(summary_path),
            "agent5/live-reports/junit.xml": _digest(junit_path),
        },
    }), encoding="utf-8")

    report_data = {
        "run_id": RUN_ID,
        "story_id": "KEY-1",
        "mode": "replay",
        "status": "COMPLETED",
        "created_at": "2025-01-01T01:01:01Z",
        "requirements": [{
            "id": "KEY-1-REQ-001",
            "requirement_type": "FUNCTIONAL",
            "description": "Search public flight availability",
        }],
        "scenarios": [{
            "id": "KEY-1-SC-001",
            "kind": "POSITIVE",
            "title": "Search valid route",
            "requirement_ids": ["KEY-1-REQ-001"],
            "expected_result": "Public flight results appear",
        }],
        "cases": [{
            "id": "KEY-1-TC-001",
            "title": "Search valid route",
            "status": "Ready",
            "automation_classification": "AUTOMATABLE",
            "steps": [{
                "action": "Enter a valid route",
                "expected_observation": "Public flight results are displayed",
            }],
            "expected_result": "Public flight results are displayed",
        }],
        "execution": {
            "status": "PASSED",
            "execution_mode": "REPLAY_BROWSER_MOCK",
            "live_execution": False,
            "evidence_classification": "REPLAY",
            "results": [{
                "test_case_id": "KEY-1-TC-001",
                "pytest_node_id": "tests/test_search.py::test_search",
                "status": "PASS",
            }],
            "artifacts": {
                "execution_summary": f"runs/{RUN_ID}/agent5/live-reports/execution-summary.json",
                "junit_xml": f"runs/{RUN_ID}/agent5/live-reports/junit.xml",
                "evidence_manifest": f"runs/{RUN_ID}/agent5/live-reports/evidence-manifest.json",
            },
        },
        "automation": {
            "auto_approval_status": "APPROVED",
            "locator_verification_mode": "VERIFIED_REPLAY_FIXTURE",
            "intake": {"cases": []},
        },
        "artifacts": {
            "execution_summary": f"runs/{RUN_ID}/agent5/live-reports/execution-summary.json",
            "junit_xml": f"runs/{RUN_ID}/agent5/live-reports/junit.xml",
            "evidence_manifest": f"runs/{RUN_ID}/agent5/live-reports/evidence-manifest.json",
        },
    }
    return report_data, {
        "summary": {
            "metrics": {
                "execution_coverage": {
                    "status": "MEASURED",
                    "numerator": 1,
                    "denominator": 1,
                    "percent": 100.0,
                },
                "pass_coverage": {
                    "status": "MEASURED",
                    "numerator": 1,
                    "denominator": 1,
                    "percent": 100.0,
                },
            },
        },
        "rows": [],
    }


def test_extent_report_is_validated_registered_and_added_to_report_pack(tmp_path: Path) -> None:
    run, rtm = _fixture_run(tmp_path)
    service = ExtentReportService(tmp_path)

    entry = service.generate(RUN_ID, run, rtm)

    assert entry is not None
    report_path = tmp_path / entry["path"]
    assert report_path.is_file()
    assert entry["validated_result_count"] == 1
    assert entry["sha256"] == _digest(report_path)
    assert run["artifact_registry"]["extent_report"]["validated"] is True
    html = report_path.read_text(encoding="utf-8")
    assert "Agent timeline" in html
    assert "Priority and testing-type distribution" in html
    assert "RTM requirement-to-test trace" in html
    assert "Python environment" in html
    assert "KEY-1-TC-001" in html
    assert "reports/AEROTEST_OPS_Extent_Report.html" in json.loads(
        (tmp_path / run["artifacts"]["evidence_manifest"]).read_text(encoding="utf-8")
    )["files"]

    pack = service.add_workbook_and_pack(RUN_ID, run, rtm, {})
    assert pack is not None
    pack_path = tmp_path / pack["path"]
    assert pack_path.is_file() and pack["sha256"] == _digest(pack_path)
    with ZipFile(pack_path) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert "reports/AEROTEST_OPS_Extent_Report.html" in names
        assert "run/agent5/live-reports/junit.xml" in names
        assert "run/agent5/live-reports/pytest.html" not in names
        assert not any(name.lower().endswith((".env", ".pem", ".key")) for name in names)
    workbook = load_workbook(tmp_path / run["artifacts"]["agent_workbook"], read_only=True)
    try:
        assert "Agent 6 Extent" in workbook.sheetnames
        assert "Evidence Manifest" in workbook.sheetnames
    finally:
        workbook.close()


def test_live_extent_report_regeneration_keeps_prior_replay_report_separate(tmp_path: Path) -> None:
    run, rtm = _fixture_run(tmp_path)
    service = ExtentReportService(tmp_path)
    replay_entry = service.generate(RUN_ID, run, rtm)
    assert replay_entry is not None
    replay_path = tmp_path / replay_entry["path"]
    replay_bytes = replay_path.read_bytes()
    (tmp_path / "outputs" / RUN_ID / "checksums.json").write_text(json.dumps([{
        "relative_path": replay_path.relative_to(tmp_path / "outputs" / RUN_ID).as_posix(),
        "size_bytes": replay_path.stat().st_size,
        "sha256": _digest(replay_path),
        "classification": "REPLAY",
    }]), encoding="utf-8")
    run["artifact_registry"]["extent_report"]["evidence_classification"] = "MIXED"

    summary_path = tmp_path / run["artifacts"]["execution_summary"]
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    summary.update({
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "evidence_classification": "LIVE",
    })
    summary_path.write_text(json.dumps(summary), encoding="utf-8")
    manifest_path = tmp_path / run["artifacts"]["evidence_manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["evidence_classification"] = "LIVE"
    manifest["files"]["agent5/live-reports/execution-summary.json"] = _digest(summary_path)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    run["mode"] = "live"
    run.setdefault("report", {})["evidence_classification"] = "MIXED"
    run["execution"].update({
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "evidence_classification": "LIVE",
    })

    live_entry = service.generate(RUN_ID, run, rtm)

    assert live_entry is not None
    assert live_entry["path"] == f"outputs/{RUN_ID}/LIVE/AEROTEST_OPS_Extent_Report.html"
    assert replay_path.read_bytes() == replay_bytes
    assert _digest(tmp_path / live_entry["path"]) == live_entry["sha256"]
    pack = service.add_workbook_and_pack(
        RUN_ID, run, rtm, {"summary": "Partial coverage: public search only."},
    )
    assert pack is not None
    assert pack["path"] == f"outputs/{RUN_ID}/LIVE/AEROTEST_OPS_Report_Pack.zip"
    with ZipFile(tmp_path / pack["path"]) as archive:
        assert archive.testzip() is None
    workbook = load_workbook(tmp_path / run["artifacts"]["agent_workbook"], read_only=True)
    try:
        assert workbook["Agent 6 Report"]["A9"].value == "Requirement Count"
        assert workbook["Agent 6 Report"]["B9"].value == 1
    finally:
        workbook.close()


def test_extent_report_rejects_summary_junit_status_mismatch(tmp_path: Path) -> None:
    run, rtm = _fixture_run(tmp_path)
    junit_path = tmp_path / run["artifacts"]["junit_xml"]
    junit_path.write_text(
        '<testsuite tests="1"><testcase classname="tests.test_search" name="test_search">'
        '<failure message="assertion failed"/></testcase></testsuite>',
        encoding="utf-8",
    )
    manifest_path = tmp_path / run["artifacts"]["evidence_manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["agent5/live-reports/junit.xml"] = _digest(junit_path)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="summary reports a pass"):
        ExtentReportService(tmp_path).generate(RUN_ID, run, rtm)


def test_extent_report_rejects_evidence_checksum_mismatch(tmp_path: Path) -> None:
    run, rtm = _fixture_run(tmp_path)
    manifest_path = tmp_path / run["artifacts"]["evidence_manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["agent5/live-reports/junit.xml"] = "0" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ValueError, match="checksum mismatch"):
        ExtentReportService(tmp_path).generate(RUN_ID, run, rtm)


def test_extent_report_view_requires_matching_registered_checksum(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    report_path = tmp_path / "outputs" / RUN_ID / "AEROTEST_OPS_Extent_Report.html"
    report_path.parent.mkdir(parents=True)
    report_path.write_text("<!doctype html><title>AEROTEST OPS</title>", encoding="utf-8")
    run_root = tmp_path / "runs" / RUN_ID
    run_root.mkdir(parents=True)
    registry = {
        "path": report_path.relative_to(tmp_path).as_posix(),
        "sha256": _digest(report_path),
        "size_bytes": report_path.stat().st_size,
        "validated": True,
        "validated_result_count": 1,
        "evidence_classification": "REPLAY",
    }
    (run_root / "run.json").write_text(json.dumps({
        "run_id": RUN_ID,
        "story_id": "KEY-1",
        "status": "COMPLETED",
        "mode": "replay",
        "artifacts": {"extent_report": registry["path"]},
        "artifact_registry": {"extent_report": registry},
        "execution": {"execution_mode": "REPLAY_BROWSER_MOCK", "live_execution": False},
    }), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    response = client.get(f"/run/{RUN_ID}/artifact/extent_report/view")
    assert response.status_code == 200
    assert response.mimetype == "text/html"
    assert "script-src 'self' 'unsafe-inline'" in response.headers["Content-Security-Policy"]

    report_path.write_text("<!doctype html><title>tampered</title>", encoding="utf-8")
    assert client.get(f"/run/{RUN_ID}/artifact/extent_report/view").status_code == 404


def test_extent_report_view_rejects_artifacts_outside_approved_output_directory(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    run_root = tmp_path / "runs" / RUN_ID
    run_root.mkdir(parents=True)
    outside = tmp_path / "outputs" / "OTHER-RUN" / "report.html"
    outside.parent.mkdir(parents=True)
    outside.write_text("not this run", encoding="utf-8")
    relative = outside.relative_to(tmp_path).as_posix()
    (run_root / "run.json").write_text(json.dumps({
        "run_id": RUN_ID,
        "artifacts": {"extent_report": relative},
        "artifact_registry": {
            "extent_report": {
                "path": relative,
                "sha256": _digest(outside),
                "size_bytes": outside.stat().st_size,
                "validated": True,
                "validated_result_count": 1,
            },
        },
    }), encoding="utf-8")
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")

    assert dashboard.app.test_client().get(
        f"/run/{RUN_ID}/artifact/extent_report/view"
    ).status_code == 404
