import hashlib
import json
import subprocess
from zipfile import ZipFile

import pytest

from agent_platform.mcp_servers import artifact_mcp_server
from agent_platform.services import agent4_live_pipeline as live_pipeline
from agent_platform.services.automation_artifacts import AutomationArtifactStore
from agent_platform.services.agent4_live_pipeline import (
    LIVE_URL,
    POLICY_AUTHORITY,
    POLICY_VERSION,
    TEST_CASE_ID,
    _load_live_evidence,
    _project_files,
    _registry_digest,
    _upgrade_locator_registry,
    _validate_agent3_source,
)


def _write_source_live_evidence(root):
    evidence_dir = root / "agent4" / "live-discovery"
    evidence_dir.mkdir(parents=True)
    screenshot = evidence_dir / "public-homepage.png"
    screenshot.write_bytes(b"fixture screenshot bytes")
    report = {
        "run_id": "RUN-20261118-135216",
        "requested_url": LIVE_URL,
        "final_url": LIVE_URL,
        "page_status": "PUBLIC_PAGE_AVAILABLE",
        "discovery_classification": "DISCOVERY_EVIDENCE",
    }
    report_path = evidence_dir / "locator-discovery.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    registry = {
        "schema_version": 1,
        "registry_version": "RUN-20261118-135216.1",
        "run_id": "RUN-20261118-135216",
        "story_id": "KEY-1",
        "target_url": LIVE_URL,
        "page_status": "PUBLIC_PAGE_AVAILABLE",
        "live_discovery_verified": True,
        "entries": [{
            "semantic_control": "one_way_label",
            "strategy": "label_to_control_relationship",
            "locator": 'label[for="One-Way"]',
            "verification": {"match_count": 1, "visible": True, "enabled": True},
            "rechecked_after_refresh": True,
        }],
        "evidence": {
            "report": "locator-discovery.json",
            "screenshot": screenshot.name,
            "report_sha256": hashlib.sha256(report_path.read_bytes()).hexdigest(),
            "screenshot_sha256": hashlib.sha256(screenshot.read_bytes()).hexdigest(),
        },
        "reviewer_identity": "DEMO_UNAUTHENTICATED",
        "production_package_authorized": False,
    }
    registry["registry_sha256"] = _registry_digest(registry)
    (evidence_dir / "locator-registry.json").write_text(json.dumps(registry), encoding="utf-8")
    return root, registry, report_path, screenshot


def test_live_registry_uses_policy_authority_and_recalculated_checksum(tmp_path):
    source_root, source, report_path, screenshot_path = _write_source_live_evidence(tmp_path)
    loaded, _ = _load_live_evidence(source_root)
    registry = _upgrade_locator_registry(
        loaded,
        run_id="RUN-20261118-140001",
        source_run_id="RUN-20261118-135216",
        report_path=report_path,
        screenshot_path=screenshot_path,
    )

    assert registry["verification_authority"] == POLICY_AUTHORITY
    assert registry["verification_policy_version"] == POLICY_VERSION
    assert registry["verification_mode"] == "VERIFIED_LIVE"
    assert "reviewer_identity" not in registry
    assert "production_package_authorized" not in registry
    assert registry["registry_sha256"] == _registry_digest(registry)
    assert source["registry_sha256"] == _registry_digest(source)


def test_live_registry_rejects_tampered_discovery_report(tmp_path):
    source_root, _, report_path, _ = _write_source_live_evidence(tmp_path)
    report_path.write_text('{"page_status":"PUBLIC_PAGE_AVAILABLE"}', encoding="utf-8")

    with pytest.raises(ValueError, match="report checksum"):
        _load_live_evidence(source_root)


def test_live_package_uses_only_the_verified_registry_locator(tmp_path):
    source_root, source, report_path, screenshot_path = _write_source_live_evidence(tmp_path)
    registry, _ = _load_live_evidence(source_root)
    registry = _upgrade_locator_registry(
        registry,
        run_id="RUN-20261118-140002",
        source_run_id="RUN-20261118-135216",
        report_path=report_path,
        screenshot_path=screenshot_path,
    )
    registry["eligibility_reasons"] = []
    registry["production_package_eligible"] = True
    for entry in registry["entries"]:
        entry["eligibility_reasons"] = []
        entry["production_package_eligible"] = True
    registry["registry_sha256"] = _registry_digest(registry)
    requirement = {
        "id": "KEY-1-AC-001",
        "requirement_type": "AC",
        "description": "Select the One-Way trip option.",
        "status": "Ready",
    }
    scenario = {
        "id": "KEY-1-TS-FUNC-001",
        "kind": "Functional",
        "name": "Select One-Way trip",
        "description": "Select One-Way before searching.",
        "requirement_ids": ["KEY-1-AC-001"],
        "status": "Ready",
    }
    case = {
        "id": TEST_CASE_ID,
        "scenario_id": "KEY-1-TS-FUNC-001",
        "requirement_ids": ["KEY-1-AC-001"],
        "title": "Select the One-Way trip control",
        "objective": "Select One-Way and observe it selected.",
        "status": "Ready",
        "automation_candidate": True,
        "expected_result": "The One-Way control is selected.",
        "test_data_strategy": {"source": "CONFIGURATION", "dataset_key": "KEY-1-ONE-WAY-LIVE"},
        "steps": [{
            "step_number": 1,
            "action": "Select the One-Way trip control.",
            "expected_observation": "The One-Way control is selected.",
        }],
    }

    files = _project_files(
        "RUN-20261118-140002", "RUN-20261118-135216",
        requirement, scenario, case, registry,
        {"run_id": "RUN-20261118-140002", "page_status": "PUBLIC_PAGE_AVAILABLE"},
        screenshot_path.read_bytes(),
    )
    locator_source = files["src/irctc_automation/locators/home_locators.py"].decode()
    registry_bytes = files["manifests/locator-registry.json"]

    assert 'entry["locator"]' in locator_source
    assert 'label[for=\\"One-Way\\"]' in registry_bytes.decode()
    assert "DEMO_UNAUTHENTICATED" not in registry_bytes.decode()
    assert json.loads(registry_bytes)["registry_sha256"] == registry["registry_sha256"]
    assert files["manifests/locator-discovery.json"]
    assert files["evidence/public-homepage.png"] == screenshot_path.read_bytes()
    assert source["entries"][0]["locator"] == 'label[for="One-Way"]'


def test_agent3_source_requires_ready_traceable_case():
    requirement = {"id": "KEY-1-AC-001", "status": "Ready"}
    scenario = {"id": "KEY-1-TS-FUNC-001", "status": "Ready"}
    case = {
        "id": TEST_CASE_ID,
        "scenario_id": "KEY-1-TS-FUNC-001",
        "requirement_ids": ["KEY-1-AC-001"],
        "status": "Ready",
        "automation_candidate": True,
        "expected_result": "The One-Way control is selected.",
        "test_data_strategy": {"source": "REPLAY_FIXTURE"},
    }
    source = {
        "story_id": "KEY-1",
        "requirements": [requirement],
        "scenarios": [scenario],
        "cases": [case],
    }

    _, _, selected_case = _validate_agent3_source(source)
    assert selected_case["id"] == TEST_CASE_ID
    assert selected_case["test_data_strategy"]["source"] == "CONFIGURATION"
    case["status"] = "Needs clarification"
    with pytest.raises(ValueError, match="must be Ready"):
        _validate_agent3_source(source)


def test_stubbed_live_handoff_generates_agent6_rtm_and_workbooks(tmp_path, monkeypatch):
    source_id = "RUN-20261118-135216"
    source_root = tmp_path / "runs" / source_id
    source_root.mkdir(parents=True)
    requirement = {
        "id": "KEY-1-AC-001",
        "requirement_type": "AC",
        "description": "Select the One-Way trip option.",
        "source": "Validated Agent 3 source",
        "status": "Ready",
    }
    scenario = {
        "id": "KEY-1-TS-FUNC-001",
        "kind": "Functional",
        "name": "Select One-Way trip",
        "description": "Select One-Way before searching.",
        "requirement_ids": ["KEY-1-AC-001"],
        "status": "Ready",
    }
    case = {
        "id": TEST_CASE_ID,
        "scenario_id": "KEY-1-TS-FUNC-001",
        "requirement_ids": ["KEY-1-AC-001"],
        "title": "Select the One-Way trip control",
        "objective": "Select One-Way and observe it selected.",
        "status": "Ready",
        "automation_candidate": True,
        "automation_classification": "Automatable",
        "expected_result": "The One-Way control is selected.",
        "clarification": "",
        "test_data_strategy": {"source": "REPLAY_FIXTURE", "dataset_key": "KEY-1-ONE-WAY-REPLAY"},
        "steps": [{
            "step_number": 1,
            "action": "Select the One-Way trip control.",
            "expected_observation": "The One-Way control is selected.",
        }],
    }
    source_store = AutomationArtifactStore(source_root / "agent4" / "upstream-artifacts.sqlite3")
    requirement_ref = source_store.save(source_id, "KEY-1", "requirements", [requirement])
    scenario_ref = source_store.save(source_id, "KEY-1", "scenarios", [scenario])
    case_ref = source_store.save(source_id, "KEY-1", "test_cases", [case])
    (source_root / "run.json").write_text(json.dumps({
        "run_id": source_id,
        "story_id": "KEY-1",
        "requirements": [requirement],
        "scenarios": [scenario],
        "cases": [case],
        "automation": {
            "intake": {
                "cases": [{
                    "test_case_id": TEST_CASE_ID,
                    "upstream_artifact_id": case_ref.artifact_id,
                }],
            },
        },
    }), encoding="utf-8")
    _, registry, _, _ = _write_source_live_evidence(source_root)

    def fake_run(arguments, cwd, *, timeout=120, env=None):
        if "compileall" in arguments:
            return subprocess.CompletedProcess(arguments, 0, "", "")
        if "--collect-only" in arguments:
            return subprocess.CompletedProcess(arguments, 0, f"{live_pipeline.NODE_ID}\n", "")
        report_dir = tmp_path / "runs" / "RUN-20261118-140003" / "agent5" / "reports"
        report_dir.mkdir(parents=True, exist_ok=True)
        (report_dir / "pytest.html").write_text("<html>1 passed</html>", encoding="utf-8")
        (report_dir / "junit.xml").write_text(
            '<testsuites><testsuite tests="1" failures="0" errors="0">'
            '<testcase classname="tests.test_key1_one_way" name="test_select_one_way_trip_control"/>'
            "</testsuite></testsuites>",
            encoding="utf-8",
        )
        (report_dir / "KEY-1-TC-001.png").write_bytes(b"live-test-screenshot")
        (report_dir / "live-browser.json").write_text(json.dumps({
            "page_status": "PUBLIC_PAGE_AVAILABLE",
            "browser_name": "chrome",
            "browser_version": "155.0",
            "driver_version": "155.0",
            "url": LIVE_URL,
        }), encoding="utf-8")
        return subprocess.CompletedProcess(arguments, 0, "1 passed in 0.01s\n", "")

    monkeypatch.setattr(live_pipeline, "_run", fake_run)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")
    result = live_pipeline.run_agent4_live_one_way(
        "RUN-20261118-140003",
        tmp_path,
        source_replay_run_id=source_id,
    )
    run_root = tmp_path / "runs" / result["run_id"]

    assert result["execution"]["execution_mode"] == "LIVE"
    assert result["execution"]["results"][0]["test_case_id"] == TEST_CASE_ID
    assert result["execution"]["browser_version"] == "155.0"
    assert result["automation"]["auto_approval_status"] == "AUTO_APPROVED_BY_POLICY"
    assert result["automation"]["package_status"] == "BUILD_VALIDATED_NOT_LIVE_EXECUTED"
    assert result["agent5_handoff"]["locator_registry_sha256"] == result["automation"]["locator_registry_sha256"]
    assert result["agent5_handoff"]["zip_sha256"]
    assert all(
        result["artifacts"][name]
        for name in (
            "browser_screenshot", "pytest_html", "junit_xml", "automation_log",
            "console_output", "execution_summary", "evidence_manifest",
            "agent6_execution_report", "agent_workbook", "rtm_excel",
            "locator_registry", "locator_discovery", "locator_evidence_screenshot",
        )
    )
    registry_bytes = (run_root / "agent4" / "python-working-copy" / "manifests" / "locator-registry.json").read_bytes()
    assert hashlib.sha256(registry_bytes).hexdigest() == result["automation"]["locator_registry_sha256"]
    registry_record = json.loads(registry_bytes)
    assert registry_record["registry_sha256"] == _registry_digest(registry_record)
    assert "reviewer_identity" not in registry_record
    assert registry_record["verification_authority"] == POLICY_AUTHORITY
    with ZipFile(run_root / "agent4" / f"AEROTEST_OPS_{result['run_id']}_PYTHON_SELENIUM_EXECUTABLE.zip") as archive:
        assert archive.read("manifests/locator-registry.json") == registry_bytes
        assert archive.read("src/irctc_automation/locators/home_locators.py")
    rtm = json.loads((run_root / "reports" / "rtm.json").read_text(encoding="utf-8"))
    assert rtm["rows"][0]["pytest_results"][0]["status"] == "PASS"
    assert rtm["summary"]["metrics"]["execution_coverage"]["percent"] == 100
    saved = json.loads(artifact_mcp_server.get_artifact(
        result["run_id"], result["agent5_artifact_mcp_reference"]["artifact_id"]
    ))
    assert saved["execution_mode"] == "LIVE"
    assert (run_root / "reports" / "agent-workflow.xlsx").is_file()
    assert (run_root / "reports" / "rtm.xlsx").is_file()
