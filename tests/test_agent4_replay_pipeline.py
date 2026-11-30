import hashlib
import json
import zipfile

from agent_platform.mcp_servers import artifact_mcp_server
from agent_platform.services.agent4_replay_pipeline import (
    TEST_CASE_ID,
    run_agent4_replay_fixture,
)
from agent_platform.services.automation_package_integrity import verify_archive


def test_agent4_agent5_agent6_replay_vertical_slice(tmp_path, monkeypatch):
    artifact_db = tmp_path / "artifact-mcp.db"
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", artifact_db)
    historical = tmp_path / "runs" / "RUN-20200101-000001" / "run.json"
    historical.parent.mkdir(parents=True)
    historical.write_text('{"historical":true}\n', encoding="utf-8")
    before = historical.read_bytes()

    run = run_agent4_replay_fixture("RUN-20261118-130001", tmp_path)
    run_root = tmp_path / "runs" / run["run_id"]
    agent4 = run_root / "agent4"
    project = agent4 / "python-working-copy"
    assert project.is_dir()
    for path in (
        "pyproject.toml", "requirements.txt", "pytest.ini", "conftest.py",
        "README_EXECUTION.md", "config/settings.example.yaml",
        "src/irctc_automation/locators/home_locators.py",
        "src/irctc_automation/pages/base_page.py",
        "src/irctc_automation/pages/home_page.py",
        "tests/test_key1_one_way.py",
        "test_data/fixtures/one_way.html",
        "manifests/source-manifest.json",
    ):
        assert (project / path).is_file()

    assert run["automation"]["auto_approval_status"] == "AUTO_APPROVED_REPLAY_PACKAGE"
    assert run["automation"]["package_status"] == "REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED"
    assert run["execution"]["execution_mode"] == "REPLAY_BROWSER_MOCK"
    assert run["execution"]["status"] == "PASSED"
    assert run["execution"]["results"][0]["test_case_id"] == TEST_CASE_ID
    assert run["agent5_handoff"]["live_execution_allowed"] is False
    assert run["agent5_handoff"]["implemented_test_case_ids"] == [TEST_CASE_ID]
    assert run["agent5_handoff"]["locator_verification_mode"] == "VERIFIED_REPLAY_FIXTURE"

    for artifact_key in ("agent4_plan_zip", "agent4_executable_zip"):
        archive_path = tmp_path / run["artifacts"][artifact_key]
        assert archive_path.is_file()
        checksum = verify_archive(archive_path)
        with zipfile.ZipFile(archive_path) as archive:
            assert "SHA256-MANIFEST.json" in archive.namelist()
            manifest = json.loads(archive.read("SHA256-MANIFEST.json"))
            assert all(
                hashlib.sha256(archive.read(name)).hexdigest() == digest
                for name, digest in manifest["files"].items()
            )
            if artifact_key == "agent4_plan_zip":
                members = set(archive.namelist()) - {"SHA256-MANIFEST.json"}
                assert "automation-plan.md" in members
                assert "PACKAGE_CLASSIFICATION.json" in members
                classification = json.loads(archive.read("PACKAGE_CLASSIFICATION.json"))
                assert classification["package_type"] == "NON_EXECUTABLE_PLAN"
                assert classification["executable"] is False
                assert "Non-executable" in archive.read("automation-plan.md").decode()
                assert not any(
                    name.endswith((".py", ".pyc", ".pyd", ".exe"))
                    for name in members
                )
        if artifact_key == "agent4_executable_zip":
            assert checksum == run["agent5_handoff"]["zip_sha256"]

    for key in ("pytest_html", "junit_xml", "automation_log", "console_output",
                "execution_summary", "evidence_manifest"):
        assert (tmp_path / run["agent5_execution_report"]["artifacts"][key]).is_file()
    assert (run_root / "agent6" / "execution-report.json").is_file()
    saved = json.loads(artifact_mcp_server.get_artifact(
        run["run_id"], run["agent5_artifact_mcp_reference"]["artifact_id"]
    ))
    assert saved["test_case_results"][0]["test_case_id"] == TEST_CASE_ID
    assert saved["execution_mode"] == "REPLAY_BROWSER_MOCK"
    monkeypatch.setattr(artifact_mcp_server, "RUNS_ROOT", tmp_path / "runs")
    from ui import app as dashboard
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()
    detail = client.get(f"/run/{run['run_id']}")
    assert detail.status_code == 200
    assert b"VERIFIED_REPLAY_FIXTURE" in detail.data
    assert b"AUTO_APPROVED_REPLAY_PACKAGE" in detail.data
    report_page = client.get(f"/run/{run['run_id']}/reports")
    assert report_page.status_code == 200
    assert b"Agent hand-off graph" in report_page.data
    assert b"Agent 6" in report_page.data
    for key in ("agent4_plan_zip", "agent4_executable_zip", "pytest_html", "junit_xml",
                "evidence_manifest", "agent6_execution_report"):
        assert client.get(f"/run/{run['run_id']}/artifact/{key}").status_code == 200

    rtm = json.loads((tmp_path / run["artifacts"]["agent6_rtm"]).read_text(encoding="utf-8"))
    assert rtm["rows"][0]["test_case_ids"] == [TEST_CASE_ID]
    assert rtm["rows"][0]["automation_implemented"] is True
    assert rtm["rows"][0]["python_test_mappings"][0]["test_case_id"] == TEST_CASE_ID
    assert rtm["rows"][0]["pytest_results"][0]["status"] == "PASS"
    source_manifest = json.loads((project / "manifests/source-manifest.json").read_text(encoding="utf-8"))
    assert source_manifest["files"]["manifests/validation-report.json"]
    assert run["automation"]["auto_approval_status"] == json.loads(
        (tmp_path / run["artifacts"]["agent4_decision"]).read_text(encoding="utf-8")
    )["decision"]
    workbook = __import__("openpyxl").load_workbook(
        tmp_path / run["artifacts"]["agent_workbook"], data_only=True
    )
    assert "Agent 4 Automation" in workbook.sheetnames
    assert "Agent 5 Execution" in workbook.sheetnames
    assert workbook["Agent 4 Automation"]["D2"].value == TEST_CASE_ID
    assert "pytest node" in workbook["Agent 5 Execution"]["C14"].value
    assert historical.read_bytes() == before
