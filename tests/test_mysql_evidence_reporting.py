"""Reporting uses sanitized adapter snapshots, never a database or browser.

Parent ordering: enrich the adapter result with explicit authorized/reviewer/read_at
metadata, persist it under agent6 and register it before generating Extent, workbook,
pack and publication. Keep stored created_at distinct from the actual read time.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from jinja2 import Environment
from openpyxl import load_workbook
import pytest

from agent_platform.services.artifact_publication import ArtifactPublicationService
from agent_platform.services.extent_report_service import ExtentReportService
from agent_platform.services.workbook_service import AgentWorkbookService, mysql_evidence_snapshot


RUN_ID = "RUN-20261127-181635"
KEY = "mysql_evidence_verification"


def _sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


@pytest.fixture
def reporting_run(tmp_path, monkeypatch):
    def forbidden(*_args, **_kwargs):
        raise AssertionError("Reporting must not invoke database, browser or network operations")

    monkeypatch.setattr("subprocess.run", forbidden)
    monkeypatch.setattr("socket.create_connection", forbidden)
    monkeypatch.setattr(
        "agent_platform.services.mysql_evidence_verification.verify_mysql_evidence", forbidden,
    )
    captured = {}
    template = Environment(autoescape=True).from_string(
        '<html><title>AEROTEST OPS</title><body>Validated results {{ validated_result_count }}'
        '<pre>{{ log_content }}</pre></body></html>'
    )

    class CapturingTemplate:
        def render(self, **data):
            captured.update(data)
            return template.render(**data)

    monkeypatch.setattr(Environment, "get_template", lambda *_args, **_kwargs: CapturingTemplate())
    run = {
        "run_id": RUN_ID, "story_id": "KEY-6", "status": "COMPLETED",
        "requirements": [], "scenarios": [], "cases": [], "artifacts": {},
        "execution": {
            "status": "PASSED", "execution_mode": "LIVE_BROWSER", "live_execution": True,
            "evidence_classification": "LIVE", "exit_code": 0,
            "results": [{"test_case_id": "KEY-6-TC-001", "status": "PASS"}],
            "browser": "Not the database browser", "dataset": "Not the database dataset",
        },
    }
    summary = {"run_id": RUN_ID, **run["execution"], "test_case_results": run["execution"]["results"]}
    sources = {
        "execution_summary": json.dumps(summary).encode(),
        "junit_xml": b'<testsuite tests="1"><testcase name="test_search" time="0.1"/></testsuite>',
        "evidence_manifest": json.dumps({"run_id": RUN_ID, "files": {}}).encode(),
        "console_output": b"Search-only execution log.", "automation_log": b"Search completed.",
        "pytest_html": b"<html>Search result</html>", "agent6_execution_report": b"{}",
        "agent4_plan_zip": b"mock plan archive", "agent4_executable_zip": b"mock executable archive",
        "rtm_excel": b"mock RTM", "agent_workbook": b"mock workbook",
    }
    directory = tmp_path / "runs" / RUN_ID / "agent5" / "reports"
    directory.mkdir(parents=True)
    for key, content in sources.items():
        path = directory / f"{key}.txt"
        path.write_bytes(content)
        run["artifacts"][key] = path.relative_to(tmp_path).as_posix()
    rtm = {
        "summary": {
            "coverage_status": "PARTIAL",
            "metrics": {"execution_coverage": {"percent": 25, "numerator": 1, "denominator": 4}},
        },
        "rows": [],
    }
    return run, rtm, captured


def _add_evidence(root: Path, run: dict, status: str, disposition: str = "INSERTED") -> dict:
    evidence = {
        "status": status, "table": "aerotest_evidence_verification",
        "message": "Evidence matched on an independent database read." if status == "PASS"
        else "Evidence verification could not be confirmed.",
        "verification_id": "b" * 64,
        "authorized": status != "BLOCKED", "reviewer": "=reviewer <script>example</script>",
        "read_at": "2026-11-27T12:45:10+00:00",
    }
    if status == "PASS":
        evidence.update(
            record={
                "verification_id": evidence["verification_id"], "execution_id": RUN_ID,
                "run_id": RUN_ID, "dataset": "KEY6-onward-return", "browser": "chromium",
                "status": "PASS", "screenshot_path": f"runs/{RUN_ID}/agent5/reports/search.png",
                "screenshot_sha256": "a" * 64, "reviewer": evidence["reviewer"],
            },
            created_at="2026-11-27T12:40:00", disposition=disposition,
        )
    directory = root / "runs" / RUN_ID / "agent6"
    directory.mkdir(exist_ok=True)
    path = directory / "mysql-evidence-verification.json"
    path.write_text(json.dumps(evidence), encoding="utf-8")
    run["artifacts"][KEY] = path.relative_to(root).as_posix()
    run["execution"][KEY] = evidence
    manifest_path = root / run["artifacts"]["evidence_manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][path.relative_to(root / "runs" / RUN_ID).as_posix()] = _sha(path.read_bytes())
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    return evidence


@pytest.mark.parametrize("status,disposition", [
    ("PASS", "INSERTED"), ("PASS", "EXISTING"), ("FAILED", ""), ("BLOCKED", ""),
])
def test_mysql_snapshot_in_extent_workbook_pack_and_publication(reporting_run, tmp_path, status, disposition):
    run, rtm, captured = reporting_run
    evidence = _add_evidence(tmp_path, run, status, disposition)
    original_execution, original_rtm = deepcopy(run["execution"]), deepcopy(rtm)
    service = ExtentReportService(tmp_path)
    entry = service.generate(RUN_ID, run, rtm)
    pack = service.add_workbook_and_pack(RUN_ID, run, rtm, {})
    assert entry["validated_result_count"] == captured["pass_count"] == 1
    assert captured["failure_count"] == 0
    assert captured["metrics"] == original_rtm["summary"]["metrics"]
    assert run["execution"] == original_execution and rtm == original_rtm
    assert captured["requirements"] == captured["cases"] == []
    assert "MySQL Evidence Verification" in captured["log_content"]
    snapshot = json.loads(captured["log_content"].split("excluded from coverage)\n", 1)[1])
    assert snapshot["status"] == status
    assert snapshot["authorized"] is evidence["authorized"]
    assert snapshot["verification_id"] == evidence["verification_id"]
    assert snapshot["read_at"] == evidence["read_at"]
    assert snapshot["record"]["browser"] == ("chromium" if status == "PASS" else "Not recorded")
    html = (tmp_path / entry["path"]).read_text(encoding="utf-8")
    assert "&lt;script&gt;" in html and "<script>" not in html
    artifact = next(item for item in captured["evidence"] if item["key"] == KEY)
    source = tmp_path / run["artifacts"][KEY]
    assert artifact["sha256"] == _sha(source.read_bytes())
    assert artifact["classification"] == "LIVE"
    workbook = load_workbook(tmp_path / run["artifacts"]["agent_workbook"], data_only=False)
    try:
        rows = list(workbook["MySQL Evidence Verification"].iter_rows(min_row=2, values_only=True))
        values = {(row[0], row[1]): row[2] for row in rows}
        assert values["Verification", "Status"] == status
        assert values["Verification", "Explicit authorization"] is evidence["authorized"]
        assert values["Verification", "Reviewer"] == "'" + evidence["reviewer"]
        assert values["Verification", "Verification ID"] == evidence["verification_id"]
        assert values["Verification", "Read timestamp"] == evidence["read_at"]
        assert values["Verification", "Stored row timestamp"] == evidence.get("created_at", "Not recorded")
        assert values["Verification", "Disposition"] == evidence.get("disposition", "Not recorded")
        for key, value in snapshot["record"].items():
            expected = "'" + value if value.startswith("=") else value
            assert values["Actual record", key] == expected
        assert "excluded from case and requirement coverage" in values["Verification", "Coverage"]
        manifest_keys = [row[0] for row in workbook["Evidence Manifest"].iter_rows(min_row=2, values_only=True)]
        assert manifest_keys.count(KEY) == 1
    finally:
        workbook.close()
    with ZipFile(tmp_path / pack["path"]) as archive:
        name = "run/" + source.relative_to(tmp_path / "runs" / RUN_ID).as_posix()
        assert archive.read(name) == source.read_bytes()
        manifest = json.loads(archive.read("REPORT_PACK_MANIFEST.json"))
        assert manifest["files"][name] == {"sha256": _sha(source.read_bytes()), "size_bytes": source.stat().st_size}
    publication = ArtifactPublicationService().publish(RUN_ID, tmp_path, run)
    record = next(item for item in publication.files if Path(item.source_run_path).name == source.name)
    assert record.classification == "LIVE"
    assert (tmp_path / record.published_path).read_bytes() == source.read_bytes()
    assert Path(record.published_path).parts[0] == "evidence"
    checksums = json.loads((tmp_path / "evidence" / RUN_ID / "checksums.json").read_text())
    assert any(item["sha256"] == _sha(source.read_bytes()) for item in checksums)


def test_absent_verification_is_optional_and_never_inferred(reporting_run, tmp_path):
    run, rtm, captured = reporting_run
    service = ExtentReportService(tmp_path)
    service.generate(RUN_ID, run, rtm)
    pack = service.add_workbook_and_pack(RUN_ID, run, rtm, {})
    assert captured["log_content"] == "Search-only execution log."
    workbook = load_workbook(tmp_path / run["artifacts"]["agent_workbook"])
    try:
        assert "MySQL Evidence Verification" not in workbook.sheetnames
    finally:
        workbook.close()
    with ZipFile(tmp_path / pack["path"]) as archive:
        assert not any("mysql" in name for name in archive.namelist())
    publication = ArtifactPublicationService().publish(RUN_ID, tmp_path, run)
    assert not any(KEY in warning for warning in publication.warnings)


@pytest.mark.parametrize("evidence", [{}, {"status": "BLOCKED"}, {"status": "FAILED"}])
def test_missing_facts_remain_unrecorded_without_browser_or_source_fallback(reporting_run, tmp_path, evidence):
    run, rtm, captured = reporting_run
    _add_evidence(tmp_path, run, "PASS")
    run["execution"][KEY] = evidence
    ExtentReportService(tmp_path).generate(RUN_ID, run, rtm)
    snapshot = mysql_evidence_snapshot(run)
    assert snapshot["status"] == evidence.get("status", "Not recorded")
    assert all(snapshot[key] == "Not recorded" for key in (
        "authorized", "reviewer", "read_at", "created_at", "verification_id", "disposition",
    ))
    assert set(snapshot["record"].values()) == {"Not recorded"}
    assert '"status": "PASS"' not in captured["log_content"]


def test_adapter_created_at_is_not_misrepresented_as_read_time(reporting_run, tmp_path):
    run, _, _ = reporting_run
    evidence = _add_evidence(tmp_path, run, "PASS")
    for field in ("authorized", "reviewer", "read_at"):
        del evidence[field]
    snapshot = mysql_evidence_snapshot(run)
    assert snapshot["authorized"] == snapshot["read_at"] == "Not recorded"
    assert snapshot["reviewer"] == evidence["record"]["reviewer"]
    assert snapshot["created_at"] == evidence["created_at"]
    assert snapshot["status"] == "PASS"


def test_workbook_deduplicates_registered_evidence(reporting_run, tmp_path):
    run, rtm, _ = reporting_run
    _add_evidence(tmp_path, run, "BLOCKED")
    run["execution"]["artifacts"] = {KEY: run["artifacts"][KEY]}
    path = AgentWorkbookService().generate(RUN_ID, tmp_path / "runs", run, rtm, {})
    workbook = load_workbook(path)
    try:
        keys = [row[0] for row in workbook["Evidence Manifest"].iter_rows(min_row=2, values_only=True)]
        assert keys.count(KEY) == 1
    finally:
        workbook.close()


def test_missing_registered_snapshot_cannot_be_published(reporting_run, tmp_path):
    run, _, _ = reporting_run
    _add_evidence(tmp_path, run, "FAILED")
    (tmp_path / run["artifacts"][KEY]).unlink()
    with pytest.raises(FileNotFoundError, match=KEY):
        ArtifactPublicationService().publish(RUN_ID, tmp_path, run)


def test_manifest_tampering_is_rejected(reporting_run, tmp_path):
    run, rtm, _ = reporting_run
    _add_evidence(tmp_path, run, "FAILED")
    (tmp_path / run["artifacts"][KEY]).write_text('{"status": "PASS"}', encoding="utf-8")
    with pytest.raises(ValueError, match="checksum mismatch"):
        ExtentReportService(tmp_path).generate(RUN_ID, run, rtm)


@pytest.mark.parametrize("operation", ["report", "publication"])
def test_mysql_artifact_cannot_escape_run_root(reporting_run, tmp_path, operation):
    run, rtm, _ = reporting_run
    outside = tmp_path / "other-evidence.json"
    outside.write_text('{"status": "PASS"}', encoding="utf-8")
    run["artifacts"][KEY] = outside.relative_to(tmp_path).as_posix()
    with pytest.raises(ValueError, match="outside"):
        if operation == "report":
            ExtentReportService(tmp_path).generate(RUN_ID, run, rtm)
        else:
            ArtifactPublicationService().publish(RUN_ID, tmp_path, run)
