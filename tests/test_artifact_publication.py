import hashlib
import json

import pytest

from agent_platform.services.artifact_publication import ArtifactPublicationService


def test_publishes_outputs_and_manifests_for_unchanged_run(tmp_path):
    run_id = "RUN-20261201-010203"
    run_root = tmp_path / "runs" / run_id
    reports = run_root / "reports"
    reports.mkdir(parents=True)
    sources = {
        "execution_log": run_root / "execution.log",
        "agent_workbook": reports / "agent-workflow.xlsx",
        "rtm_excel": reports / "rtm.xlsx",
        "executive_summary": reports / "executive-summary.json",
    }
    for key, path in sources.items():
        path.write_bytes(f"{key} artifact".encode("utf-8"))

    run = {
        "run_id": run_id,
        "story_id": "KEY-1",
        "status": "COMPLETED_UNCHANGED",
        "execution": {
            "status": "NOT_EXECUTED_UNCHANGED",
            "execution_mode": "NOT_STARTED",
            "exit_code": None,
            "results": [],
        },
        "artifacts": {
            key: path.relative_to(tmp_path).as_posix()
            for key, path in sources.items()
        },
    }

    publication = ArtifactPublicationService().publish(run_id, tmp_path, run)

    assert publication.status.startswith("PUBLICATION_COMPLETED")
    assert {item.classification for item in publication.files} == {"NOT_EXECUTED"}
    for group in ("evidence", "logs", "outputs"):
        manifest_path = tmp_path / group / run_id / "checksums.json"
        assert manifest_path.is_file()
        records = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert all(record["classification"] == "NOT_EXECUTED" for record in records)
        for record in records:
            published = tmp_path / group / run_id / record["relative_path"]
            source = tmp_path / record["source_path"]
            expected_hash = hashlib.sha256(source.read_bytes()).hexdigest()
            assert published.is_file()
            assert published.stat().st_size == record["size_bytes"]
            assert expected_hash == record["sha256"]
            assert hashlib.sha256(published.read_bytes()).hexdigest() == record["sha256"]
    assert json.loads(
        (tmp_path / "evidence" / run_id / "checksums.json").read_text(encoding="utf-8")
    ) == []


def test_final_execution_replaces_only_manifested_not_executed_artifacts(tmp_path):
    run_id = "RUN-20261201-010204"
    run_root = tmp_path / "runs" / run_id
    reports = run_root / "reports"
    reports.mkdir(parents=True)
    initial_artifacts = {
        "execution_log": run_root / "execution.log",
        "agent_workbook": reports / "agent-workflow.xlsx",
        "rtm_excel": reports / "rtm.xlsx",
        "executive_summary": reports / "executive-summary.json",
    }
    for key, path in initial_artifacts.items():
        path.write_text(f"initial {key}", encoding="utf-8")

    run = {
        "run_id": run_id,
        "story_id": "KEY-5",
        "status": "AUTOMATION_PLAN_PENDING",
        "execution": {
            "status": "NOT_EXECUTED",
            "execution_mode": "NOT_STARTED",
            "exit_code": None,
            "results": [],
        },
        "artifacts": {
            key: path.relative_to(tmp_path).as_posix()
            for key, path in initial_artifacts.items()
        },
    }
    service = ArtifactPublicationService()
    initial_publication = service.publish(run_id, tmp_path, run)
    assert {item.classification for item in initial_publication.files} == {"NOT_EXECUTED"}

    for key, path in initial_artifacts.items():
        path.write_text(f"final live {key}", encoding="utf-8")
    live_artifact_keys = (
        "evidence_manifest",
        "pytest_html",
        "junit_xml",
        "automation_log",
        "console_output",
        "agent6_execution_report",
        "agent4_plan_zip",
        "agent4_executable_zip",
    )
    for key in live_artifact_keys:
        path = run_root / "agent5" / f"{key}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{key} evidence", encoding="utf-8")
        initial_artifacts[key] = path
    run["status"] = "COMPLETED_WITH_LIVE_EVIDENCE"
    run["execution"] = {
        "status": "PASSED",
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "evidence_classification": "LIVE",
        "exit_code": 0,
        "results": [{"test_case_id": "KEY-5-TC-003", "status": "PASS"}],
    }
    run["artifacts"].update({
        key: path.relative_to(tmp_path).as_posix()
        for key, path in initial_artifacts.items()
    })

    final_publication = service.publish(run_id, tmp_path, run)

    assert final_publication.status.startswith("PUBLICATION_COMPLETED")
    assert {item.classification for item in final_publication.files} == {"LIVE"}
    for group in ("outputs", "logs", "evidence"):
        manifest_path = tmp_path / group / run_id / "checksums.json"
        records = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert all(record["classification"] == "LIVE" for record in records)
        for record in records:
            published = tmp_path / group / run_id / record["relative_path"]
            assert hashlib.sha256(published.read_bytes()).hexdigest() == record["sha256"]
    workbook_record = next(
        item for item in final_publication.files
        if item.source_run_path.endswith("agent-workflow.xlsx")
    )
    assert workbook_record.sha256 == hashlib.sha256(
        initial_artifacts["agent_workbook"].read_bytes()
    ).hexdigest()


def test_final_execution_rejects_modified_unexecuted_publication(tmp_path):
    run_id = "RUN-20261201-010205"
    run_root = tmp_path / "runs" / run_id
    reports = run_root / "reports"
    reports.mkdir(parents=True)
    artifacts = {
        "execution_log": run_root / "execution.log",
        "agent_workbook": reports / "agent-workflow.xlsx",
        "rtm_excel": reports / "rtm.xlsx",
        "executive_summary": reports / "executive-summary.json",
    }
    for key, path in artifacts.items():
        path.write_text(f"initial {key}", encoding="utf-8")
    run = {
        "run_id": run_id,
        "story_id": "KEY-5",
        "status": "AUTOMATION_PLAN_PENDING",
        "execution": {
            "status": "NOT_EXECUTED",
            "execution_mode": "NOT_STARTED",
            "exit_code": None,
            "results": [],
        },
        "artifacts": {key: path.relative_to(tmp_path).as_posix() for key, path in artifacts.items()},
    }
    service = ArtifactPublicationService()
    service.publish(run_id, tmp_path, run)
    published_log = tmp_path / "logs" / run_id / "execution.log"
    published_log.write_text("untracked modification", encoding="utf-8")
    artifacts["execution_log"].write_text("final live execution", encoding="utf-8")
    for key in (
        "evidence_manifest", "pytest_html", "junit_xml", "automation_log",
        "console_output", "agent6_execution_report", "agent4_plan_zip",
        "agent4_executable_zip",
    ):
        path = run_root / "agent5" / f"{key}.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("evidence", encoding="utf-8")
        artifacts[key] = path
    run["execution"] = {
        "status": "PASSED",
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "evidence_classification": "LIVE",
        "results": [{"status": "PASS"}],
    }
    run["artifacts"].update({key: path.relative_to(tmp_path).as_posix() for key, path in artifacts.items()})

    with pytest.raises(FileExistsError, match="Published artifact differs"):
        service.publish(run_id, tmp_path, run)


def test_live_publication_preserves_prior_replay_artifacts_and_indexes_both_classes(tmp_path):
    run_id = "RUN-20261201-010207"
    run_root = tmp_path / "runs" / run_id
    sources = {
        "execution_log": run_root / "execution.log",
        "evidence_manifest": run_root / "agent5" / "evidence-manifest.json",
        "pytest_html": run_root / "agent5" / "pytest.html",
        "junit_xml": run_root / "agent5" / "junit.xml",
        "automation_log": run_root / "agent5" / "automation.log",
        "console_output": run_root / "agent5" / "console-output.txt",
        "agent_workbook": run_root / "reports" / "agent-workflow.xlsx",
        "rtm_excel": run_root / "reports" / "rtm.xlsx",
        "agent6_execution_report": run_root / "agent6" / "execution-report.json",
        "agent4_plan_zip": run_root / "agent4" / "plan.zip",
        "agent4_executable_zip": run_root / "agent4" / "executable.zip",
        "extent_report": tmp_path / "outputs" / run_id / "AEROTEST_OPS_Extent_Report.html",
        "report_pack": tmp_path / "outputs" / run_id / "AEROTEST_OPS_Report_Pack.zip",
    }
    for path in sources.values():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"replay {path.name}", encoding="utf-8")
    run = {
        "run_id": run_id,
        "story_id": "KEY-7",
        "status": "COMPLETED_WITH_REPLAY_EVIDENCE",
        "execution": {
            "status": "PASSED",
            "execution_mode": "REPLAY_BROWSER_MOCK",
            "live_execution": False,
            "evidence_classification": "REPLAY",
            "exit_code": 0,
            "results": [{"status": "PASS"}],
        },
        "artifacts": {
            key: path.relative_to(tmp_path).as_posix()
            for key, path in sources.items()
        },
        "artifact_registry": {
            "extent_report": {
                "path": sources["extent_report"].relative_to(tmp_path).as_posix(),
                "validated": True,
            },
        },
    }
    service = ArtifactPublicationService()
    service.publish(run_id, tmp_path, run)
    replay_log = tmp_path / "logs" / run_id / "console-output.txt"
    replay_contents = replay_log.read_text(encoding="utf-8")
    sources["console_output"].write_text("live console output", encoding="utf-8")
    sources["extent_report"].write_text("updated extent report before publication", encoding="utf-8")
    sources["report_pack"].write_text("updated report pack before publication", encoding="utf-8")
    live_output_dir = tmp_path / "outputs" / run_id / "LIVE"
    live_output_dir.mkdir(parents=True)
    live_extent_report = live_output_dir / sources["extent_report"].name
    live_report_pack = live_output_dir / sources["report_pack"].name
    live_extent_report.write_text("live extent report", encoding="utf-8")
    live_report_pack.write_text("live report pack", encoding="utf-8")
    sources["extent_report"] = live_extent_report
    sources["report_pack"] = live_report_pack
    run["artifacts"]["extent_report"] = live_extent_report.relative_to(tmp_path).as_posix()
    run["artifacts"]["report_pack"] = live_report_pack.relative_to(tmp_path).as_posix()
    run["status"] = "COMPLETED_WITH_LIVE_EVIDENCE"
    run["execution"] = {
        "status": "PASSED",
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "evidence_classification": "LIVE",
        "exit_code": 0,
        "results": [{"status": "PASS"}],
    }
    run["artifact_registry"]["extent_report"].update({
        "path": live_extent_report.relative_to(tmp_path).as_posix(),
        "sha256": hashlib.sha256(live_extent_report.read_bytes()).hexdigest(),
        "size_bytes": live_extent_report.stat().st_size,
        "validated": True,
    })

    publication = service.publish(run_id, tmp_path, run)

    live_log = tmp_path / "logs" / run_id / "LIVE" / "console-output.txt"
    assert publication.status.startswith("PUBLICATION_COMPLETED")
    assert replay_log.read_text(encoding="utf-8") == replay_contents
    assert live_log.read_text(encoding="utf-8") == "live console output"
    checksums = json.loads(
        (tmp_path / "logs" / run_id / "checksums.json").read_text(encoding="utf-8")
    )
    assert {(item["relative_path"], item["classification"]) for item in checksums} >= {
        ("console-output.txt", "REPLAY"),
        ("LIVE/console-output.txt", "LIVE"),
    }
    for item in checksums:
        published = tmp_path / "logs" / run_id / item["relative_path"]
        assert hashlib.sha256(published.read_bytes()).hexdigest() == item["sha256"]
    output_checksums = json.loads(
        (tmp_path / "outputs" / run_id / "checksums.json").read_text(encoding="utf-8")
    )
    output_paths = {
        item["relative_path"]: item["classification"] for item in output_checksums
    }
    assert "AEROTEST_OPS_Extent_Report.html" not in output_paths
    assert "AEROTEST_OPS_Report_Pack.zip" not in output_paths
    assert output_paths["LIVE/AEROTEST_OPS_Extent_Report.html"] == "LIVE"
    assert output_paths["LIVE/AEROTEST_OPS_Report_Pack.zip"] == "LIVE"
    assert any("unverified prior artifact omitted" in warning for warning in publication.warnings)


def test_refreshes_published_artifact_when_manifest_verifies_same_classification(tmp_path):
    run_id = "RUN-20261201-010206"
    run_root = tmp_path / "runs" / run_id
    reports = run_root / "reports"
    reports.mkdir(parents=True)
    sources = {
        "execution_log": run_root / "execution.log",
        "agent_workbook": reports / "agent-workflow.xlsx",
        "rtm_excel": reports / "rtm.xlsx",
        "executive_summary": reports / "executive-summary.json",
        "evidence_manifest": run_root / "agent5" / "evidence-manifest.json",
        "pytest_html": run_root / "agent5" / "pytest.html",
        "junit_xml": run_root / "agent5" / "junit.xml",
        "automation_log": run_root / "agent5" / "automation.log",
        "console_output": run_root / "agent5" / "console-output.txt",
        "agent6_execution_report": run_root / "agent6" / "execution-report.json",
        "agent4_plan_zip": run_root / "agent4" / "plan.zip",
        "agent4_executable_zip": run_root / "agent4" / "executable.zip",
    }
    for path in sources.values():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"initial {path.name}", encoding="utf-8")
    run = {
        "run_id": run_id,
        "story_id": "KEY-3",
        "status": "COMPLETED_WITH_LIVE_EVIDENCE",
        "execution": {
            "status": "PASSED",
            "execution_mode": "LIVE_BROWSER",
            "live_execution": True,
            "evidence_classification": "LIVE",
            "results": [{"status": "PASS"}],
        },
        "artifacts": {key: path.relative_to(tmp_path).as_posix() for key, path in sources.items()},
    }
    service = ArtifactPublicationService()
    service.publish(run_id, tmp_path, run)
    sources["agent_workbook"].write_text("updated workbook with Agent 6 Extent sheet", encoding="utf-8")

    refreshed = service.publish(run_id, tmp_path, run)

    assert refreshed.status.startswith("PUBLICATION_COMPLETED")
    record = next(item for item in refreshed.files if item.source_run_path.endswith("agent-workflow.xlsx"))
    published_path = tmp_path / record.published_path
    assert published_path.read_text(encoding="utf-8") == "updated workbook with Agent 6 Extent sheet"
    assert record.sha256 == hashlib.sha256(sources["agent_workbook"].read_bytes()).hexdigest()
