"""Supplemental prebooking evidence must never become mapped test coverage."""
from __future__ import annotations

import base64
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from jinja2 import Environment
from openpyxl import load_workbook
import pytest

from agent_platform.services.artifact_publication import (
    ArtifactPublicationService,
    PUBLIC_PREBOOKING_ARTIFACTS,
    PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS,
)
from agent_platform.services.extent_report_service import ExtentReportService
from agent_platform.services.workbook_service import AgentWorkbookService


RUN_ID = "RUN-20261126-170801"
SAFETY_FIELDS = (
    "credentials_entered", "passenger_details_entered", "authentication_submitted",
    "booking_submitted", "payment_submitted",
)
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def report_fixture(tmp_path, monkeypatch):
    # Mock only template loading: the parent owns the production UI template.
    captured = {}
    template = Environment(autoescape=True).from_string(
        '<html><title>AEROTEST OPS</title><body>Validated results {{ validated_result_count }}'
        '<pre>{{ log_content }}</pre>{% for item in screenshots %}'
        '<img alt="{{ item.label }}" src="data:{{ item.mime }};base64,{{ item.data }}">'
        '{% endfor %}</body></html>'
    )

    class CapturingTemplate:
        def render(self, **data):
            captured.update(data)
            return template.render(**data)

    monkeypatch.setattr(Environment, "get_template", lambda *_args, **_kwargs: CapturingTemplate())
    run_root = tmp_path / "runs" / RUN_ID
    report_dir = run_root / "agent5" / "reports"
    report_dir.mkdir(parents=True)
    result = {"test_case_id": "KEY-6-TC-001", "status": "PASS"}
    run = {
        "run_id": RUN_ID, "story_id": "KEY-6", "status": "COMPLETED",
        "requirements": [], "scenarios": [], "cases": [],
        "execution": {
            "status": "PASSED", "execution_mode": "LIVE_BROWSER", "live_execution": True,
            "evidence_classification": "LIVE", "results": [result], "exit_code": 0,
        },
        "artifacts": {},
    }
    summary = {"run_id": RUN_ID, **run["execution"], "test_case_results": [result]}
    sources = {
        "execution_summary": json.dumps(summary).encode(),
        "junit_xml": b'<testsuite tests="1"><testcase name="test_search" time="0.1"/></testsuite>',
        "console_output": b"Search-only execution log.",
        "automation_log": b"Search completed.",
        "pytest_html": b"<html>Search result</html>",
        "agent6_execution_report": b"{}",
        "agent4_plan_zip": b"mock plan archive",
        "agent4_executable_zip": b"mock executable archive",
        "rtm_excel": b"mock RTM",
        "agent_workbook": b"mock workbook",
    }
    for key, content in sources.items():
        path = report_dir / f"{key}.txt"
        path.write_bytes(content)
        run["artifacts"][key] = path.relative_to(tmp_path).as_posix()
    manifest = report_dir / "evidence-manifest.json"
    manifest.write_text(json.dumps({"run_id": RUN_ID, "files": {}}), encoding="utf-8")
    run["artifacts"]["evidence_manifest"] = manifest.relative_to(tmp_path).as_posix()
    rtm = {"summary": {"coverage_status": "PARTIAL", "metrics": {"execution_coverage": {"percent": 100, "numerator": 1, "denominator": 1}}}, "rows": []}
    return run, rtm, captured


def _add_prebooking(root: Path, run: dict, status: str = "PASS") -> dict:
    directory = root / "runs" / RUN_ID / "agent5" / "reports"
    evidence = {
        "status": status, "reviewer": "=reviewer <script>alert(1)</script>",
        "scope": "Public prebooking only; no authentication or submission",
        "selection_source": "LOWEST_PRICE",
        "checks": {
            "fares_panel": {"status": status, "detail": "Observed public fare options"},
            "results_restored": {"status": "PASS", "visible": True},
        },
        "screenshots": {}, **dict.fromkeys(SAFETY_FIELDS, False),
    }
    for key in PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS:
        path = directory / f"{key}.png"
        path.write_bytes(PNG)
        run["artifacts"][key] = path.relative_to(root).as_posix()
        evidence["screenshots"][path.name] = _sha(PNG)
    path = directory / "public-prebooking.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")
    run["artifacts"]["public_prebooking_report"] = path.relative_to(root).as_posix()
    run["execution"]["public_prebooking"] = evidence
    manifest_path = root / run["artifacts"]["evidence_manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for key in PUBLIC_PREBOOKING_ARTIFACTS:
        source = root / run["artifacts"][key]
        manifest["files"][source.relative_to(root / "runs" / RUN_ID).as_posix()] = _sha(source.read_bytes())
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return evidence


@pytest.mark.parametrize("status", ["PASS", "FAILED", "BLOCKED_NO_INVENTORY"])
@pytest.mark.parametrize("classification", ["LIVE", "REPLAY"])
def test_prebooking_report_pack_workbook_and_publication(report_fixture, tmp_path, status, classification):
    run, rtm, captured = report_fixture
    if classification == "REPLAY":
        run["execution"].update(execution_mode="REPLAY_BROWSER_MOCK", live_execution=False, evidence_classification="REPLAY")
        path = tmp_path / run["artifacts"]["execution_summary"]
        summary = json.loads(path.read_text())
        summary.update(run["execution"])
        path.write_text(json.dumps(summary), encoding="utf-8")
    original_execution = deepcopy(run["execution"])
    original_rtm = deepcopy(rtm)
    evidence = _add_prebooking(tmp_path, run, status)
    service = ExtentReportService(tmp_path)
    entry = service.generate(RUN_ID, run, rtm)
    pack = service.add_workbook_and_pack(RUN_ID, run, rtm, {})
    assert entry["validated_result_count"] == 1
    assert entry["evidence_classification"] == classification
    assert captured["pass_count"] == 1 and captured["failure_count"] == 0
    assert captured["requirements"] == captured["cases"] == []
    assert captured["metrics"] == original_rtm["summary"]["metrics"]
    assert rtm == original_rtm
    assert {key: run["execution"][key] for key in original_execution} == original_execution
    assert len(captured["screenshots"]) == len(PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS)
    for item in captured["screenshots"]:
        assert base64.b64decode(item["data"]) == PNG
        assert item["sha256"] == _sha(PNG)
    evidence_rows = {row["key"]: row for row in captured["evidence"]}
    assert all(evidence_rows[key]["classification"] == classification for key in PUBLIC_PREBOOKING_ARTIFACTS)
    html = (tmp_path / entry["path"]).read_text(encoding="utf-8")
    assert "Authorized public prebooking checks" in html and status in html
    assert "fares_panel" in html and "results_restored" in html
    assert "&lt;script&gt;" in html and "<script>" not in html
    assert all(name in html for name in SAFETY_FIELDS)
    workbook = load_workbook(tmp_path / run["artifacts"]["agent_workbook"], data_only=False)
    try:
        rows = list(workbook["Authorized Public Prebooking"].iter_rows(min_row=2, values_only=True))
        values = {row[1]: row[2] for row in rows}
        assert values["Status"] == status and values["Classification"] == classification
        assert values["Reviewer"] == "'" + evidence["reviewer"]
        assert all(values[name] is False for name in SAFETY_FIELDS)
        assert "excluded from case and requirement coverage" in values["Coverage"]
        assert values["fares_panel"] == status
        assert sum(row[0] == "Screenshot" for row in rows) == len(PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS)
        manifest_keys = {row[0] for row in workbook["Evidence Manifest"].iter_rows(min_row=2, values_only=True)}
        assert set(PUBLIC_PREBOOKING_ARTIFACTS) <= manifest_keys
    finally:
        workbook.close()
    with ZipFile(tmp_path / pack["path"]) as archive:
        manifest = json.loads(archive.read("REPORT_PACK_MANIFEST.json"))
        assert manifest["evidence_classification"] == classification
        for key in PUBLIC_PREBOOKING_ARTIFACTS:
            source = tmp_path / run["artifacts"][key]
            name = "run/" + source.relative_to(tmp_path / "runs" / RUN_ID).as_posix()
            content = archive.read(name)
            assert content == source.read_bytes()
            assert manifest["files"][name] == {"sha256": _sha(content), "size_bytes": len(content)}
    publication = ArtifactPublicationService().publish(RUN_ID, tmp_path, run)
    records = {Path(item.source_run_path).name: item for item in publication.files}
    for key in PUBLIC_PREBOOKING_ARTIFACTS:
        source = tmp_path / run["artifacts"][key]
        record = records[source.name]
        assert record.classification == classification
        assert record.sha256 == _sha(source.read_bytes())
        assert (tmp_path / record.published_path).read_bytes() == source.read_bytes()
        if key in PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS:
            assert Path(record.published_path).parent.name == "screenshots"
    manifest = json.loads((tmp_path / "evidence" / RUN_ID / "checksums.json").read_text())
    for record in manifest:
        content = (tmp_path / "evidence" / RUN_ID / record["relative_path"]).read_bytes()
        assert _sha(content) == record["sha256"]


def test_search_only_reports_remain_unchanged(report_fixture, tmp_path):
    run, rtm, captured = report_fixture
    service = ExtentReportService(tmp_path)
    service.generate(RUN_ID, run, rtm)
    pack = service.add_workbook_and_pack(RUN_ID, run, rtm, {})
    assert captured["log_content"] == "Search-only execution log."
    assert captured["screenshots"] == []
    workbook = load_workbook(tmp_path / run["artifacts"]["agent_workbook"])
    try:
        assert "Authorized Public Prebooking" not in workbook.sheetnames
    finally:
        workbook.close()
    with ZipFile(tmp_path / pack["path"]) as archive:
        assert not any("prebooking" in name for name in archive.namelist())
    publication = ArtifactPublicationService().publish(RUN_ID, tmp_path, run)
    assert not any(key in warning for key in PUBLIC_PREBOOKING_ARTIFACTS for warning in publication.warnings)


def test_workbook_does_not_invent_missing_safety_or_duplicate_evidence(report_fixture, tmp_path):
    run, rtm, _ = report_fixture
    _add_prebooking(tmp_path, run)
    del run["execution"]["public_prebooking"]["credentials_entered"]
    run["execution"]["artifacts"] = {
        key: run["artifacts"][key] for key in PUBLIC_PREBOOKING_ARTIFACTS
    }
    path = AgentWorkbookService().generate(RUN_ID, tmp_path / "runs", run, rtm, {})
    workbook = load_workbook(path)
    try:
        values = {
            row[1]: row[2]
            for row in workbook["Authorized Public Prebooking"].iter_rows(min_row=2, values_only=True)
        }
        assert values["credentials_entered"] == "Not recorded"
        keys = [row[0] for row in workbook["Evidence Manifest"].iter_rows(min_row=2, values_only=True)]
        assert all(keys.count(key) == 1 for key in PUBLIC_PREBOOKING_ARTIFACTS)
    finally:
        workbook.close()


def test_missing_registered_prebooking_file_cannot_be_published(report_fixture, tmp_path):
    run, _, _ = report_fixture
    _add_prebooking(tmp_path, run)
    (tmp_path / run["artifacts"]["live_fares_screenshot"]).unlink()
    with pytest.raises(FileNotFoundError, match="live_fares_screenshot"):
        ArtifactPublicationService().publish(RUN_ID, tmp_path, run)


def test_prebooking_screenshot_checksum_mismatch_is_rejected(report_fixture, tmp_path):
    run, rtm, _ = report_fixture
    _add_prebooking(tmp_path, run)
    (tmp_path / run["artifacts"]["live_fares_screenshot"]).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum mismatch"):
        ExtentReportService(tmp_path).generate(RUN_ID, run, rtm)


@pytest.mark.parametrize("operation", ["report", "pack", "publication"])
def test_prebooking_artifacts_cannot_escape_run(report_fixture, tmp_path, operation):
    run, rtm, _ = report_fixture
    _add_prebooking(tmp_path, run)
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    run["artifacts"]["public_prebooking_report"] = outside.as_posix()
    service = ExtentReportService(tmp_path)
    with pytest.raises(ValueError, match="outside"):
        if operation == "report":
            service.generate(RUN_ID, run, rtm)
        elif operation == "publication":
            ArtifactPublicationService().publish(RUN_ID, tmp_path, run)
        else:
            output = tmp_path / "outputs" / RUN_ID / "report.html"
            output.parent.mkdir(parents=True)
            output.write_text("report")
            service._create_report_pack(RUN_ID, run, {"path": output.as_posix(), "evidence_classification": "LIVE"})


@pytest.mark.parametrize("status", ["FAILED", "BLOCKED_NO_INVENTORY"])
@pytest.mark.parametrize("story_id", ["KEY-1", "KEY-6", "KEY-7"])
def test_early_prebooking_failure_publishes_without_package(report_fixture, tmp_path, status, story_id):
    run, rtm, _ = report_fixture
    _add_prebooking(tmp_path, run, status)
    run["story_id"] = story_id
    run["execution"]["results"] = []
    run["execution"]["status"] = status
    run["execution"]["exit_code"] = None
    run["artifacts"] = {
        key: run["artifacts"][key]
        for key in ("public_prebooking_report", "live_prebooking_failure_screenshot")
    }
    original_execution = deepcopy(run["execution"])
    original_rtm = deepcopy(rtm)
    assert ExtentReportService(tmp_path).generate(RUN_ID, run, rtm) is None
    publication = ArtifactPublicationService().publish(RUN_ID, tmp_path, run)
    assert len(publication.files) == 2
    assert publication.warnings == []
    assert all(item.classification == "LIVE" for item in publication.files)
    for item in publication.files:
        assert _sha((tmp_path / item.published_path).read_bytes()) == item.sha256
    assert run["execution"] == original_execution
    assert rtm == original_rtm
    assert rtm["summary"]["coverage_status"] == "PARTIAL"
    assert "extent_report" not in run["artifacts"]


def test_prebooking_pass_does_not_bypass_normal_publication_requirements(report_fixture, tmp_path):
    run, _, _ = report_fixture
    _add_prebooking(tmp_path, run)
    run["execution"]["results"] = []
    run["artifacts"] = {"public_prebooking_report": run["artifacts"]["public_prebooking_report"]}
    with pytest.raises(ValueError, match="Mandatory publication artifacts are missing"):
        ArtifactPublicationService().publish(RUN_ID, tmp_path, run)


def test_large_prebooking_screenshot_is_packed_not_embedded(report_fixture, tmp_path):
    run, rtm, captured = report_fixture
    _add_prebooking(tmp_path, run)
    path = tmp_path / run["artifacts"]["live_fares_screenshot"]
    path.write_bytes(b"x" * (5 * 1024 * 1024 + 1))
    manifest_path = tmp_path / run["artifacts"]["evidence_manifest"]
    manifest = json.loads(manifest_path.read_text())
    manifest["files"][path.relative_to(tmp_path / "runs" / RUN_ID).as_posix()] = _sha(path.read_bytes())
    manifest_path.write_text(json.dumps(manifest))
    service = ExtentReportService(tmp_path)
    service.generate(RUN_ID, run, rtm)
    assert len(captured["screenshots"]) == len(PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS) - 1
    assert any(row["key"] == "live_fares_screenshot" for row in captured["evidence"])
    pack = service.add_workbook_and_pack(RUN_ID, run, rtm, {})
    with ZipFile(tmp_path / pack["path"]) as archive:
        assert any(name.endswith(path.name) for name in archive.namelist())
