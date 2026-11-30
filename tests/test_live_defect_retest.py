import copy
import hashlib
import json

import pytest
from openpyxl import load_workbook

from agent_platform.services.defect_service import DefectService, save_defects
from agent_platform.services.live_defect_retest import verify_live_retest
from ui import app as dashboard


SOURCE = "RUN-20261126-092732"
TARGET = "RUN-20261126-093413"
CASE = "KEY-1-TC-062"
NODE = "tests/test_live_irctc.py::test_story_specific_live_public_behavior"
PREFIX = "agent5/live-reports/"


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def evidence(tmp_path):
    runs = tmp_path / "runs"
    source = {"run_id": SOURCE, "story_id": "KEY-1", "created_at": "2026-11-26T09:27:32+05:30",
              "mode": "replay", "report": {}, "cases": [], "requirements": [], "scenarios": []}
    write_json(runs / SOURCE / "run.json", source)
    service = DefectService()
    draft = service.create_draft({
        "run_id": SOURCE, "story_id": "KEY-1", "stage": "Agent 4 live preflight",
        "category": "Data", "severity": "Major", "summary": "Unsupported origin",
        "description": "Unsupported airport XXX", "failure_classification": "BLOCKED_CASE_SCRIPT_MISMATCH",
        "evidence_classification": "REPLAY",
    })
    defect = service.transition(draft["defect_id"], "accept", "Reviewer")
    root = runs / TARGET
    result = {"test_case_id": CASE, "pytest_node_id": NODE, "status": "PASS", "failure_classification": "NONE"}
    shared = {"run_id": TARGET, "execution_mode": "LIVE_BROWSER", "live_execution": True, "status": "PASSED", "exit_code": 0}
    target = {
        "run_id": TARGET, "story_id": "KEY-1", "created_at": "2026-11-26T09:34:13+05:30",
        "mode": "live", "status": "COMPLETED_WITH_LIVE_EVIDENCE",
        "source_issue": {"raw_description": "BOM to DEL, departure offset +3 days"},
        "execution": {**shared, "results": [result]},
        "cases": [{"id": CASE, "title": "Submit a valid one-way flight search", "status": "Ready",
                   "automation_candidate": True, "steps": [{"action": "Submit search", "expected_observation": "Results appear"}]}],
        "artifacts": {"agent4_live_executable_zip": f"runs/{TARGET}/agent4/package.zip"},
    }
    write_json(root / "run.json", target)
    summary = {**shared, "test_case_id": CASE, "pytest_node_id": NODE, "execution_count": 1,
               "booking_performed": False, "payment_performed": False, "credentials_entered": False}
    report = {**shared, "test_case_results": [result], "executed_test_case_ids": [CASE], "pytest_node_ids": [NODE], "reused_without_execution": []}
    write_json(root / PREFIX / "execution-summary.json", summary)
    write_json(root / PREFIX / "agent5-execution-report.json", report)
    (root / PREFIX / "junit.xml").write_text('<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0"><testcase classname="tests.test_live_irctc" name="test_story_specific_live_public_behavior" /></testsuite></testsuites>')
    (root / "agent4").mkdir()
    (root / "agent4/package.zip").write_bytes(b"test package checksum fixture")
    manifest = {"run_id": TARGET, "execution_mode": "LIVE_BROWSER", "live_execution": True,
                "evidence_classification": "LIVE", "test_case_id": CASE,
                "package_sha256": checksum(root / "agent4/package.zip"),
                "files": {PREFIX + n: checksum(root / PREFIX / n) for n in ("execution-summary.json", "agent5-execution-report.json", "junit.xml")}}
    write_json(root / PREFIX / "evidence-manifest.json", manifest)
    return runs, source, defect, target, manifest


def link(evidence, service=None, version=None):
    runs, source, defect, _, _ = evidence
    service = service or DefectService([copy.deepcopy(defect)])
    return service.link_live_retest(defect["defect_id"], source, runs, TARGET, CASE, "Reviewer",
                                    "Origin correction verified by public search", expected_version=version or defect["version"])


def test_verified_link_preserves_original_and_is_idempotent(evidence):
    _, _, defect, _, _ = evidence
    original = copy.deepcopy(defect["original_failure"])
    service = DefectService([defect])
    linked = link(evidence, service)
    assert linked["status"] == "RETEST_PASSED"
    assert linked["evidence_classification"] == "REPLAY"
    assert linked["original_failure"] == original
    assert linked["rerun_history"][0]["mode"] == "LIVE"
    assert linked["rerun_history"][0]["reviewer"] == "Reviewer"
    again = link(evidence, service, linked["version"])
    assert again["version"] == linked["version"]
    assert len(again["rerun_history"]) == 1
    with pytest.raises(ValueError, match="updated elsewhere"):
        link(evidence, service, 1)


@pytest.mark.parametrize("state", ["pending", "rejected", "ignored"])
def test_unapproved_link_is_rejected(evidence, state):
    evidence[2]["approval_status"] = state
    with pytest.raises(ValueError, match="accepted"):
        link(evidence)


@pytest.mark.parametrize("mutation", ["replay", "story", "older", "incomplete", "case", "case_mapping", "missing", "checksum", "traversal", "absolute", "manifest_run", "unsafe", "package", "report_status", "report_result", "junit_node", "junit_failure", "execution_count"])
def test_invalid_evidence_never_marks_fixed(evidence, mutation):
    runs, source, defect, target, manifest = evidence
    root = runs / TARGET
    if mutation == "replay": target["mode"] = "replay"
    elif mutation == "story": target["story_id"] = "KEY-2"
    elif mutation == "older": target["created_at"] = source["created_at"]
    elif mutation == "incomplete": target["execution"]["status"] = "RUNNING"
    elif mutation == "case": target["cases"] = []
    elif mutation == "case_mapping": defect["test_case_id"] = "KEY-1-TC-999"
    elif mutation == "missing": (root / PREFIX / "junit.xml").unlink()
    elif mutation == "checksum": (root / PREFIX / "junit.xml").write_text("tampered")
    elif mutation == "traversal": manifest["files"]["../outside.json"] = "0" * 64
    elif mutation == "absolute": manifest["files"]["C:/outside.json"] = "0" * 64
    elif mutation == "manifest_run": manifest["run_id"] = SOURCE
    elif mutation == "package": (root / "agent4/package.zip").write_bytes(b"tampered")
    elif mutation in {"unsafe", "report_status", "execution_count"}:
        path = root / PREFIX / "execution-summary.json"
        value = json.loads(path.read_text())
        value[{"unsafe": "booking_performed", "report_status": "status", "execution_count": "execution_count"}[mutation]] = {"unsafe": True, "report_status": "FAILED", "execution_count": 0}[mutation]
        write_json(path, value)
        manifest["files"][PREFIX + path.name] = checksum(path)
    elif mutation == "report_result": target["execution"]["results"][0]["status"] = "FAIL"
    elif mutation in {"junit_node", "junit_failure"}:
        path = root / PREFIX / "junit.xml"
        text = path.read_text()
        text = text.replace("test_story_specific_live_public_behavior", "unrelated_test") if mutation == "junit_node" else text.replace(" />", "><failure>failed</failure></testcase>")
        path.write_text(text)
        manifest["files"][PREFIX + path.name] = checksum(path)
    write_json(root / "run.json", target)
    write_json(root / PREFIX / "evidence-manifest.json", manifest)
    with pytest.raises(ValueError):
        verify_live_retest(runs, source, defect, TARGET, CASE)
    assert defect["status"] == "ACCEPTED"


@pytest.mark.parametrize("same_failure,expected", [(True, "STILL_FAILING"), (False, "INCONCLUSIVE")])
def test_failed_retest_is_not_necessarily_same_defect(evidence, same_failure, expected):
    runs, source, defect, target, manifest = evidence
    root = runs / TARGET
    classification = defect["failure_classification"] if same_failure else "ENVIRONMENT_UNAVAILABLE"
    result = {"test_case_id": CASE, "pytest_node_id": NODE, "status": "FAIL", "failure_classification": classification}
    target["status"] = "LIVE_EXECUTION_FAILED"
    target["execution"].update(status="FAILED", exit_code=1, results=[result])
    write_json(root / "run.json", target)
    for filename in ("execution-summary.json", "agent5-execution-report.json"):
        path = root / PREFIX / filename
        value = json.loads(path.read_text())
        value.update(status="FAILED", exit_code=1)
        if filename.startswith("agent5"):
            value["test_case_results"] = [result]
        write_json(path, value)
        manifest["files"][PREFIX + filename] = checksum(path)
    path = root / PREFIX / "junit.xml"
    path.write_text(path.read_text().replace('failures="0"', 'failures="1"').replace(" />", "><failure>failed</failure></testcase>"))
    manifest["files"][PREFIX + path.name] = checksum(path)
    write_json(root / PREFIX / "evidence-manifest.json", manifest)
    assert link(evidence)["rerun_outcome"] == expected


def post(client, url, values):
    with client.session_transaction() as session:
        session["csrf_token"] = "test-csrf"
    return client.post(url, data={"csrf_token": "test-csrf", **values})


def test_routes_read_jira_without_writes_and_refresh_workbook(evidence, monkeypatch):
    runs, source, defect, _, _ = evidence
    defect["jira_issue_key"] = "KEY-12"
    store = runs / SOURCE / "defects/pending.json"
    save_defects(store, [defect])
    monkeypatch.setattr(dashboard, "RUNS_ROOT", runs)
    monkeypatch.setattr(dashboard, "LIVE_JIRA_ENABLED", False)
    reads = []

    class ReadOnlyJira:
        def fetch_issue_status(self, key):
            reads.append(key)
            return {"key": key, "status": "Done", "resolution": "Done", "status_category": "done"}

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", ReadOnlyJira)
    monkeypatch.setattr(dashboard, "run_live_irctc_key6", lambda *a, **kw: pytest.fail("Must not execute live"))
    monkeypatch.setattr(dashboard, "run_replay", lambda *a, **kw: pytest.fail("Must not execute replay"))
    client = dashboard.app.test_client()
    url = f"/run/{SOURCE}/defects/{defect['defect_id']}"
    base = {"reviewer": "Reviewer", "confirm_evidence": "yes", "version": str(defect["version"])}
    response = post(client, url + "/jira-status", base)
    assert response.status_code == 302
    current = json.loads(store.read_text())[0]
    assert current["status"] == "ACCEPTED", "Jira Done must not mark the defect fixed"
    assert current["jira_status_snapshot"]["status"] == "Done"
    response = post(client, url + "/link-live-retest", {**base, "version": str(current["version"]),
                    "target_run_id": TARGET, "test_case_id": CASE, "note": "Verify corrected source route"})
    assert response.status_code == 302
    current = json.loads(store.read_text())[0]
    assert current["status"] == "RETEST_PASSED"
    assert reads == ["KEY-12"]
    assert post(client, url + "/jira-status", base).status_code == 409
    assert reads == ["KEY-12"]
    page = client.get(f"/run/{SOURCE}/defects").data
    assert b"RETEST_PASSED" in page and b"Jira observed status: Done" in page and TARGET.encode() in page
    run = json.loads((runs / SOURCE / "run.json").read_text())
    workbook_path = runs.parent / run["artifacts"]["agent_workbook"]
    assert checksum(workbook_path) == run["artifact_registry"]["agent_workbook"]["sha256"]
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    rows = list(workbook["Defect Lifecycle"].values)
    row = dict(zip(rows[0], rows[1]))
    assert row["Rerun Mode"] == "LIVE" and row["Rerun Outcome"] == "FIXED"
    assert row["Jira Observed Status"] == "Done" and row["Evidence Classification"] == "REPLAY"
    workbook.close()
    assert list((runs / SOURCE / "reports/history").glob("*.xlsx"))

    class Unavailable:
        def fetch_issue_status(self, key):
            raise dashboard.JiraClientError("Jira unavailable")

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", Unavailable)
    response = post(client, url + "/jira-status", {**base, "version": str(current["version"])})
    assert response.status_code == 502
    current = json.loads(store.read_text())[0]
    assert current["status"] == "RETEST_PASSED"
    assert current["jira_status_read_state"] == "FAILED"
    assert current["jira_status_snapshot"]["status"] == "Done"
    assert b"last known, not current" in response.data


def test_validation_preserves_live_link_form_and_rejects_unconfirmed(evidence, monkeypatch):
    runs, _, defect, _, _ = evidence
    save_defects(runs / SOURCE / "defects/pending.json", [defect])
    monkeypatch.setattr(dashboard, "RUNS_ROOT", runs)
    client = dashboard.app.test_client()
    response = post(client, f"/run/{SOURCE}/defects/{defect['defect_id']}/link-live-retest", {
        "reviewer": "Reviewer", "version": str(defect["version"]),
        "target_run_id": TARGET, "test_case_id": CASE, "note": "Unsaved explanation",
    })
    assert response.status_code == 400
    assert b"Unsaved explanation" in response.data and TARGET.encode() in response.data
    assert b'open><summary>Link verified LIVE retest' in response.data


@pytest.mark.parametrize("target", [SOURCE, "../outside", "RUN-20261126-235959"])
def test_invalid_or_missing_target_is_rejected(evidence, target):
    runs, source, defect, _, _ = evidence
    with pytest.raises(ValueError):
        verify_live_retest(runs, source, defect, target, CASE)


def test_link_does_not_accept_broken_source_or_generic_unmapped_defect(evidence):
    runs, source, defect, target, _ = evidence
    target["source_issue"]["raw_description"] = "XXX to DEL, departure offset +3 days"
    write_json(runs / TARGET / "run.json", target)
    with pytest.raises(ValueError, match="unsupported airport"):
        link(evidence)
    defect["failure_classification"] = "GENERIC_FAILURE"
    with pytest.raises(ValueError, match="no verified case mapping"):
        link(evidence)


def test_jira_status_failure_recovery_preserves_lifecycle(evidence):
    defect = evidence[2]
    defect["jira_issue_key"] = "KEY-12"
    service = DefectService([defect])
    first = service.record_jira_status(defect["defect_id"], "Reviewer", None,
                                       expected_version=defect["version"], error="Unavailable")
    result = service.record_jira_status(defect["defect_id"], "Reviewer", {"key": "KEY-12", "status": "Done"},
                                        expected_version=first["version"])
    assert result["status"] == "ACCEPTED"
    assert result["jira_status_read_state"] == "CURRENT"
    assert "jira_status_read_error" not in result
    assert any(e["action"] == "jira_status_read_failed" for e in result["review_history"])


def test_malformed_nested_artifact_is_validation_error(evidence):
    runs, source, defect, target, _ = evidence
    target["execution"] = ["invalid"]
    write_json(runs / TARGET / "run.json", target)
    with pytest.raises(ValueError, match="malformed"):
        verify_live_retest(runs, source, defect, TARGET, CASE)
