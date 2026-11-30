from __future__ import annotations

import argparse
import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Any

from agent_platform.guardrails.input_validation import validate_run_id, validate_story_id
from agent_platform.config import OPENAI_MODEL
from agent_platform.models import TestSelectionRequest
from agent_platform.orchestration.graph import (
    AGENT_POLICY_VERSION,
    ARTIFACT_SCHEMA_VERSION,
    build_graph,
)
from agent_platform.services.jira_client import JiraMCPIssueClient
from agent_platform.services.agent_exports import (
    requirements_markdown,
    scenarios_markdown,
    test_cases_markdown,
)
from agent_platform.services.report_service import ReportService
from agent_platform.services.extent_report_service import ExtentReportService
from agent_platform.services.rtm_service import RTMService
from agent_platform.services.source_snapshot import build_source_snapshot
from agent_platform.services.agent_analysis_cache import AgentAnalysisCache
from agent_platform.services.agent_processing_registry import (
    AgentProcessingRegistry,
    canonical_sha256,
)
from agent_platform.services.story_identity import identity_version
from agent_platform.services.automation_artifacts import AutomationArtifactStore, load_automation_inputs
from agent_platform.services.automation_intake import assess_intake
from agent_platform.services.workbook_service import AgentWorkbookService
from agent_platform.services.artifact_publication import ArtifactPublicationService
from agent_platform.services.agent4_generalized_replay import (
    load_persisted_agent3_bundle,
    run_agent4_generalized_replay,
)
from agent_platform.services.agent4_replay_pipeline import run_agent4_replay_fixture
from agent_platform.services.agent4_live_pipeline import run_agent4_live_one_way

ROOT = Path(__file__).resolve().parent
IMMUTABLE_RUN_IDS = frozenset({"RUN-20261118-144348"})


def run_replay(
    story_id: str = "KEY-1",
    run_id: str | None = None,
    output_root: str | Path = ROOT,
    *,
    story_summary: str = "IRCTC Air flight search and validation",
    story_description: str = "",
    acceptance_criteria: list[str] | None = None,
    business_rules: list[str] | None = None,
    dependencies: list[str] | None = None,
    test_data: dict | None = None,
    use_openai: bool = False,
    source_issue: dict | None = None,
    migration_from: str | None = None,
    upstream_fixture_run_id: str | None = None,
    agent_registry_path: str | Path | None = None,
    agent_cache_root: str | Path | None = None,
    test_selection: TestSelectionRequest | dict[str, Any] | None = None,
) -> dict:
    if test_selection is not None:
        test_selection = TestSelectionRequest.model_validate(test_selection)
    story_id = validate_story_id(story_id)
    run_id = validate_run_id(run_id or datetime.now().strftime("RUN-%Y%m%d-%H%M%S"))
    output_root = Path(output_root).resolve()
    runs_root = output_root / "runs"
    run_dir = runs_root / run_id
    if run_dir.exists():
        raise FileExistsError(f"Run already exists: {run_id}")

    state = {
        "run_id": run_id,
        "selected_stories": [story_id],
        "mode": "replay",
        "focus": "flight search and login popup boundary",
        "browser": "chrome",
        "analysis_only": False,
        "story_summary": story_summary,
        "story_description": story_description,
        "acceptance_criteria": acceptance_criteria or [],
        "business_rules": business_rules or [],
        "dependencies": dependencies or [],
        "test_data": test_data or {},
        "use_openai": use_openai,
        "source_issue": source_issue,
    }
    source_fixture = None
    bundle = None
    if upstream_fixture_run_id:
        fixture_id = validate_run_id(upstream_fixture_run_id)
        if fixture_id == run_id:
            raise ValueError("A new run cannot use itself as its upstream fixture.")
        fixture_root = runs_root / fixture_id
        fixture_path = fixture_root / "run.json"
        if not fixture_path.is_file():
            raise FileNotFoundError(f"Upstream fixture run not found: {fixture_id}")
        source_fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
        if source_fixture.get("story_id") != story_id:
            raise ValueError("Upstream fixture must belong to the requested story.")
        bundle = load_persisted_agent3_bundle(fixture_root, source_fixture)
        source_issue = source_fixture.get("source_issue") or source_issue
        story_summary = source_fixture.get("requirement_summary", story_summary)
        state["source_issue"] = source_issue
        # A pinned fixture must never inherit labels from unrelated request text.
        for field in ("acceptance_criteria", "business_rules"):
            state[field] = (source_issue or {}).get(field) or []
        state["story_description"] = (source_issue or {}).get("description") or ""

    source_input = {
        "summary": story_summary,
        "description": state["story_description"],
        "acceptance_criteria": state["acceptance_criteria"],
        "business_rules": state["business_rules"],
        "dependencies": state["dependencies"],
    }

    agent_cache = None
    if source_issue is not None and source_fixture is None:
        issue_source = {
            key: source_issue.get(key)
            for key in (
                "key", "summary", "raw_description", "description", "acceptance_criteria",
                "business_rules", "dependencies", "additional_requirement_fields",
            )
        }
        source_hashes = {
            "jira_issue_sha256": canonical_sha256(issue_source),
            "source_input_sha256": canonical_sha256(source_input),
            "test_data_sha256": canonical_sha256(test_data or {}),
            "use_openai": bool(use_openai),
        }
        registry_path = Path(agent_registry_path) if agent_registry_path else (
            output_root / ".agent_processing" / "registry.sqlite3"
        )
        cache_root = Path(agent_cache_root) if agent_cache_root else (
            output_root / ".agent_processing" / "artifacts"
        )
        agent_cache = AgentAnalysisCache(
            AgentProcessingRegistry(registry_path),
            cache_root,
            story_id=story_id,
            run_id=run_id,
            input_payload=source_hashes,
            configurations={
                agent: {
                    "agent_version": AGENT_POLICY_VERSION,
                    "policy_version": AGENT_POLICY_VERSION,
                    "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
                    "analysis_model": (
                        OPENAI_MODEL if use_openai else "Deterministic local"
                    ),
                    "use_openai": bool(use_openai),
                }
                for agent in (
                    "Agent 1 - Requirements",
                    "Agent 2 - Scenarios",
                    "Agent 3 - Test Cases",
                )
            },
        )

    baseline_run = None
    for prior_dir in sorted(runs_root.glob("RUN-*"), key=lambda path: path.stat().st_mtime_ns, reverse=True):
        prior_path = prior_dir / "run.json"
        if not prior_path.is_file():
            continue
        try:
            candidate = json.loads(prior_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        if candidate.get("story_id") == story_id:
            baseline_run = candidate
            break

    state["baseline_run"] = baseline_run
    run_dir.mkdir(parents=True, exist_ok=False)
    with identity_version(output_root, story_id, run_id) as identity:
        result = build_graph(identity, source_fixture, agent_cache).invoke(state)
        result["change_impact"] = identity.manifest()
        if agent_cache:
            processing = agent_cache.processing_record()
            processing["agent_statuses"] = {
                agent: (
                    "REUSED" if agent in processing["reused_agents"] else "GENERATED"
                )
                for agent in (
                    "Agent 1 - Requirements",
                    "Agent 2 - Scenarios",
                    "Agent 3 - Test Cases",
                )
            }
            result["agent_processing"] = processing
        store = AutomationArtifactStore(run_dir / "agent4" / "upstream-artifacts.sqlite3")
        references = [
            store.save(run_id, story_id, kind, items)
            for kind, items in (
                ("requirements", result["requirements"]),
                ("scenarios", result["scenarios"]),
                ("test_cases", result["cases"]),
            )
        ]
        manifest_path = run_dir / "change-impact.json"
        pending = run_dir / ".change-impact.pending"
        pending.write_text(json.dumps(result["change_impact"], indent=2), encoding="utf-8")
        pending.replace(manifest_path)
    baseline_snapshot = None
    if source_fixture is None:
        baseline_candidates = []
        for prior_dir in runs_root.iterdir():
            if not prior_dir.is_dir() or prior_dir.name == run_id:
                continue
            prior_run_path = prior_dir / "run.json"
            prior_snapshot_path = prior_dir / "stories" / story_id / "source-snapshot.json"
            if prior_run_path.is_file() and prior_snapshot_path.is_file():
                try:
                    prior_run = json.loads(prior_run_path.read_text(encoding="utf-8"))
                    prior_snapshot = json.loads(prior_snapshot_path.read_text(encoding="utf-8"))
                    prior_requirements_path = prior_dir / "stories" / story_id / "requirements.json"
                    if prior_requirements_path.is_file():
                        prior_requirements = json.loads(prior_requirements_path.read_text(encoding="utf-8"))
                        prior_snapshot["requirements"] = prior_requirements.get("requirements", [])
                except (json.JSONDecodeError, OSError):
                    continue
                if prior_run.get("story_id") == story_id:
                    baseline_candidates.append((prior_run_path.stat().st_mtime_ns, prior_snapshot))
        if baseline_candidates:
            baseline_snapshot = max(baseline_candidates, key=lambda item: item[0])[1]

    snapshot = build_source_snapshot(
        run_id,
        story_id,
        source_issue,
        source_input,
        result["source_sections"],
        result["requirements"],
        baseline_snapshot=baseline_snapshot,
    )
    if source_fixture:
        old_snapshot_path = runs_root / upstream_fixture_run_id / "stories" / story_id / "source-snapshot.json"
        if old_snapshot_path.is_file():
            old_snapshot = json.loads(old_snapshot_path.read_text(encoding="utf-8"))
            old_requirements_path = runs_root / upstream_fixture_run_id / "stories" / story_id / "requirements.json"
            if old_requirements_path.is_file():
                old_requirements = json.loads(old_requirements_path.read_text(encoding="utf-8"))
                old_snapshot["requirements"] = old_requirements.get("requirements", [])
            snapshot = build_source_snapshot(
                run_id,
                story_id,
                source_issue,
                source_input,
                result["source_sections"],
                result["requirements"],
                baseline_snapshot=old_snapshot,
            )
            snapshot["fixture_source_run_id"] = upstream_fixture_run_id
    story_dir = run_dir / "stories" / story_id
    story_dir.mkdir(parents=True)
    automation_dir = run_dir / "automation"
    automation_dir.mkdir(parents=True)
    requirements = {
        "story_id": story_id,
        "summary": result["requirement_summary"],
        "requirements": result["requirements"],
        "clarifications": result["requirement_clarifications"],
    }
    story_artifacts = {
        "source-snapshot.json": snapshot,
        "requirements.json": requirements,
        "scenarios.json": {"story_id": story_id, "scenarios": result["scenarios"]},
        "test-cases.json": {"story_id": story_id, "test_cases": result["cases"]},
    }
    for filename, payload in story_artifacts.items():
        (story_dir / filename).write_text(json.dumps(payload, indent=2), encoding="utf-8")
    bundle = bundle or load_automation_inputs(store, *references)
    intake = assess_intake(bundle, upstream_artifact_id=references[2].artifact_id)
    intake["input_artifacts"] = [ref.model_dump() for ref in references]
    intake_path = run_dir / "agent4" / "automation-intake.json"
    intake_path.write_text(json.dumps(intake, indent=2), encoding="utf-8")
    result["automation"]["intake"] = intake
    result["automation"].update({
        "intake_status": "STRUCTURAL_SCREENING_COMPLETE",
        "eligibility_status": (
            "ELIGIBLE_WITH_EXCLUSIONS"
            if intake["candidate_count"] and intake["excluded_count"]
            else "ALL_CASES_ELIGIBLE" if intake["candidate_count"] else "NO_ELIGIBLE_CASES"
        ),
        "planning_status": "AUTOMATION_PLAN_PENDING" if intake["candidate_count"] else "NOT_STARTED",
        "locator_status": "NOT_STARTED",
        "quality_gate_status": "NOT_ASSESSED",
        "compileall_status": "NOT_RUN",
        "pytest_collection_status": "NOT_RUN",
        "auto_approval_status": "NOT_EVALUATED",
        "package_status": "NO_PACKAGE",
        "agent5_eligibility_status": "NOT_ELIGIBLE_PLAN_ONLY",
        "agent5_handoff_status": "NOT_CREATED",
        "execution_status": "NOT_STARTED",
    })
    if intake["candidate_count"]:
        result["status"] = "AUTOMATION_PLAN_PENDING"
    else:
        result["status"] = "NOT_ELIGIBLE"
    automation_script = automation_dir / f"{story_id}.feature.preview"
    automation_script.write_text(result["automation"]["script_preview"], encoding="utf-8")
    (story_dir / "requirements.md").write_text(requirements_markdown(requirements), encoding="utf-8")
    (story_dir / "scenarios.md").write_text(
        scenarios_markdown(story_id, result["scenarios"]), encoding="utf-8"
    )
    (story_dir / "test-cases.md").write_text(
        test_cases_markdown(story_id, result["cases"]), encoding="utf-8"
    )
    execution_log = run_dir / "execution.log"
    base_artifacts = {
        "change_impact": manifest_path.relative_to(output_root).as_posix(),
        "run": (run_dir / "run.json").relative_to(output_root).as_posix(),
        "requirements": (story_dir / "requirements.json").relative_to(output_root).as_posix(),
        "source_snapshot": (story_dir / "source-snapshot.json").relative_to(output_root).as_posix(),
        "requirements_markdown": (story_dir / "requirements.md").relative_to(output_root).as_posix(),
        "scenarios": (story_dir / "scenarios.json").relative_to(output_root).as_posix(),
        "scenarios_markdown": (story_dir / "scenarios.md").relative_to(output_root).as_posix(),
        "test_cases": (story_dir / "test-cases.json").relative_to(output_root).as_posix(),
        "test_cases_markdown": (story_dir / "test-cases.md").relative_to(output_root).as_posix(),
        "automation_script": automation_script.relative_to(output_root).as_posix(),
        "automation_intake": intake_path.relative_to(output_root).as_posix(),
    }
    result["artifacts"] = base_artifacts
    (run_dir / "run.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    if intake["candidate_count"] or test_selection is not None:
        pipeline_result = run_agent4_generalized_replay(
            run_id,
            output_root,
            result,
            source_bundle=bundle,
            test_selection=test_selection,
        )
        result["automation"] = pipeline_result["automation"]
        result["automation"].setdefault("intake", {})["input_artifacts"] = (
            intake["input_artifacts"]
        )
        result["execution"] = pipeline_result["execution"]
        result["status"] = pipeline_result["status"]
        result["agent5_handoff"] = pipeline_result["agent5_handoff"]
        result["agent5_execution_report"] = pipeline_result["agent5_execution_report"]
        result["agent5_artifact_mcp_reference"] = pipeline_result["agent5_artifact_mcp_reference"]
        result["artifacts"].update(pipeline_result["artifacts"])
    execution_log.write_text(
        f"mode={result['execution'].get('execution_mode', 'replay')}\n"
        f"story_id={story_id}\nstatus={result['execution']['status']}\n"
        f"external_site_execution={str(bool(result['execution'].get('live_execution'))).lower()}\n",
        encoding="utf-8",
    )

    report_path = ReportService(runs_root).generate(run_id, result)
    rtm_path = RTMService().generate(
        run_id,
        runs_root,
        result["requirements"],
        result["scenarios"],
        result["cases"],
        result["automation"],
        result["execution"],
    )
    rtm = json.loads(rtm_path.read_text(encoding="utf-8"))
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["coverage_metrics"] = rtm["summary"]["metrics"]
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    workbook_path = AgentWorkbookService().generate(
        run_id,
        runs_root,
        result,
        rtm,
        report,
    )
    rtm_excel_path = AgentWorkbookService().generate_rtm_xlsx(
        run_id,
        runs_root,
        result,
        rtm,
    )
    result["artifacts"].update({
        "run": (run_dir / "run.json").relative_to(output_root).as_posix(),
        "execution_log": execution_log.relative_to(output_root).as_posix(),
        "executive_summary": report_path.relative_to(output_root).as_posix(),
        "rtm": rtm_path.relative_to(output_root).as_posix(),
        "rtm_excel": rtm_excel_path.relative_to(output_root).as_posix(),
        "agent_workbook": workbook_path.relative_to(output_root).as_posix(),
    })
    if migration_from:
        historical_id = validate_run_id(migration_from)
        if historical_id == run_id:
            raise ValueError("A migration comparison must use a distinct historical run.")
        historical_path = runs_root / historical_id / "run.json"
        if not historical_path.is_file():
            raise FileNotFoundError(f"Historical migration run not found: {historical_id}")
        historical = json.loads(historical_path.read_text(encoding="utf-8"))
        if historical.get("story_id") != story_id:
            raise ValueError("Historical migration run must be for the same story.")
        old_rtm_path = runs_root / historical_id / "reports" / "rtm.json"
        old_rtm = (
            json.loads(old_rtm_path.read_text(encoding="utf-8"))
            if old_rtm_path.is_file()
            else {}
        )
        migration = {
            "historical_run_id": historical_id,
            "historical_policy_version": historical.get(
                "agent_policy_version", "pre-correction (version metadata absent)"
            ),
            "historical_schema_version": historical.get(
                "artifact_schema_version", "legacy (version metadata absent)"
            ),
            "historical_artifacts_mutated": False,
            "before": {
                "requirements": len(historical.get("requirements", [])),
                "scenarios": len(historical.get("scenarios", [])),
                "scenarios_by_kind": _count_by(historical.get("scenarios", []), "kind"),
                "cases_by_status": _count_by(historical.get("cases", []), "status"),
                "coverage_metrics": old_rtm.get("summary", {}).get("metrics", {
                    "mapping_coverage": old_rtm.get("summary", {}).get("coverage_percent", 0.0),
                    "executable_design_coverage": "not recorded",
                }),
            },
            "after": {
                "requirements": len(result["requirements"]),
                "scenarios": len(result["scenarios"]),
                "scenarios_by_kind": _count_by(result["scenarios"], "kind"),
                "cases_by_status": _count_by(result["cases"], "status"),
                "coverage_metrics": rtm.get("summary", {}).get("metrics", {}),
            },
        }
        migration_path = run_dir / "reports" / "migration-report.json"
        migration_path.write_text(json.dumps(migration, indent=2), encoding="utf-8")
        result["migration"] = migration
        result["artifacts"]["migration_report"] = migration_path.relative_to(output_root).as_posix()
    extent_service = ExtentReportService(output_root)
    extent_entry = extent_service.generate(run_id, result, rtm)
    if extent_entry is not None:
        report["extent_report"] = {
            "path": extent_entry["path"],
            "sha256": extent_entry["sha256"],
            "validated_result_count": extent_entry["validated_result_count"],
            "evidence_classification": extent_entry["evidence_classification"],
        }
        pack_entry = extent_service.add_workbook_and_pack(run_id, result, rtm, report)
        if pack_entry is not None:
            result["artifacts"]["extent_report"] = extent_entry["path"]
            result["artifacts"]["report_pack"] = pack_entry["path"]
    result["publication"] = asdict(
        ArtifactPublicationService().publish(run_id, output_root, result)
    )
    (run_dir / "run.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


def _count_by(items: list[dict], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        key = str(item.get(field, "Unknown"))
        counts[key] = counts.get(key, 0) + 1
    return counts


def resume_agent4(
    run_id: str,
    output_root: str | Path = ROOT,
) -> dict:
    """Resume Agent 4 only for a persisted, validated upstream run with no plan."""
    run_id = validate_run_id(run_id)
    output_root = Path(output_root).resolve()
    runs_root = output_root / "runs"
    run_dir = runs_root / run_id
    run_path = run_dir / "run.json"
    if not run_path.is_file():
        raise FileNotFoundError(f"Run not found: {run_id}")
    result = json.loads(run_path.read_text(encoding="utf-8"))
    if run_id in IMMUTABLE_RUN_IDS:
        raise ValueError(f"Historical regression run {run_id} is read-only.")
    artifacts = result.get("artifacts", {})
    if artifacts.get("agent4_plan_zip") or artifacts.get("agent5_execution_report"):
        return result
    if result.get("status") not in {"AUTOMATION_PLAN_PENDING", "AUTOMATION_PLAN_NOT_CREATED"}:
        raise ValueError(f"Agent 4 cannot resume from workflow status {result.get('status')!r}.")
    lock_path = run_dir / ".agent4-resume.lock"
    try:
        with lock_path.open("x", encoding="utf-8") as lock_file:
            lock_file.write(run_id)
    except FileExistsError as error:
        raise RuntimeError(f"Agent 4 recovery is already running for {run_id}.") from error
    try:
        bundle = load_persisted_agent3_bundle(run_dir, result)
        intake = result.get("automation", {}).get("intake", {})
        if not intake.get("candidate_count"):
            raise ValueError("The persisted run has no independently eligible Agent 4 cases.")
        pipeline_result = run_agent4_generalized_replay(
            run_id, output_root, result, source_bundle=bundle,
        )
        result["automation"] = pipeline_result["automation"]
        result["execution"] = pipeline_result["execution"]
        result["status"] = pipeline_result["status"]
        result["agent5_handoff"] = pipeline_result["agent5_handoff"]
        result["agent5_execution_report"] = pipeline_result["agent5_execution_report"]
        result["agent5_artifact_mcp_reference"] = pipeline_result["agent5_artifact_mcp_reference"]
        result.setdefault("artifacts", {}).update(pipeline_result["artifacts"])

        execution_log = run_dir / "execution.log"
        execution_log.write_text(
            f"mode={result['execution'].get('execution_mode', 'replay')}\n"
            f"story_id={result['story_id']}\nstatus={result['execution']['status']}\n"
            f"external_site_execution={str(bool(result['execution'].get('live_execution'))).lower()}\n",
            encoding="utf-8",
        )
        report_path = ReportService(runs_root).generate(run_id, result)
        rtm_path = RTMService().generate(
            run_id, runs_root, result["requirements"], result["scenarios"],
            result["cases"], result["automation"], result["execution"],
        )
        rtm = json.loads(rtm_path.read_text(encoding="utf-8"))
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report["coverage_metrics"] = rtm["summary"]["metrics"]
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        workbook_service = AgentWorkbookService()
        workbook_path = workbook_service.generate(run_id, runs_root, result, rtm, report)
        rtm_excel_path = workbook_service.generate_rtm_xlsx(run_id, runs_root, result, rtm)
        result["artifacts"].update({
            "run": run_path.relative_to(output_root).as_posix(),
            "execution_log": execution_log.relative_to(output_root).as_posix(),
            "executive_summary": report_path.relative_to(output_root).as_posix(),
            "rtm": rtm_path.relative_to(output_root).as_posix(),
            "rtm_excel": rtm_excel_path.relative_to(output_root).as_posix(),
            "agent_workbook": workbook_path.relative_to(output_root).as_posix(),
        })
        if result.get("execution", {}).get("results"):
            extent_service = ExtentReportService(output_root)
            extent_entry = extent_service.generate(run_id, result, rtm)
            if extent_entry is not None:
                report["extent_report"] = {
                    "path": extent_entry["path"],
                    "sha256": extent_entry["sha256"],
                    "validated_result_count": extent_entry["validated_result_count"],
                    "evidence_classification": extent_entry["evidence_classification"],
                }
                pack_entry = extent_service.add_workbook_and_pack(
                    run_id, result, rtm, report,
                )
                if pack_entry is not None:
                    result["artifacts"]["extent_report"] = extent_entry["path"]
                    result["artifacts"]["report_pack"] = pack_entry["path"]
            result["publication"] = asdict(
                ArtifactPublicationService().publish(run_id, output_root, result)
            )
        run_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
        return result
    finally:
        lock_path.unlink(missing_ok=True)


def run_jira_analysis(
    issue_key: str,
    run_id: str | None = None,
    output_root: str | Path = ROOT,
    *,
    test_data: dict | None = None,
    use_openai: bool = True,
    agent_registry_path: str | Path | None = None,
    agent_cache_root: str | Path | None = None,
) -> dict:
    """Fetch one Jira issue read-only and generate its local analysis artifacts."""

    issue = JiraMCPIssueClient().fetch_issue(issue_key)
    if not issue.get("summary"):
        raise ValueError(f"Jira issue {issue_key} has no summary.")
    return run_replay(
        issue["key"],
        run_id,
        output_root,
        story_summary=issue["summary"],
        story_description=issue.get("raw_description") or issue["description"],
        acceptance_criteria=issue["acceptance_criteria"],
        business_rules=issue["business_rules"],
        dependencies=issue["dependencies"],
        test_data=test_data,
        use_openai=use_openai,
        source_issue=issue,
        agent_registry_path=agent_registry_path,
        agent_cache_root=agent_cache_root,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="IRCTC Air TestOps AI demo")
    parser.add_argument("--replay", action="store_true", help="Run replay mode without external systems")
    parser.add_argument(
        "--agent4-replay-fixture",
        action="store_true",
        help="Create and execute the isolated Agent 4/5 replay fixture acceptance flow",
    )
    parser.add_argument(
        "--agent4-live-one-way",
        action="store_true",
        help="Build and execute only KEY-1-TC-001 against the allowlisted public homepage",
    )
    parser.add_argument(
        "--source-replay-run-id",
        default="RUN-20261118-135216",
        help="Historical Agent 3/replay run supplying the verified live locator evidence",
    )
    parser.add_argument(
        "--resume-live-execution",
        action="store_true",
        help="Finalize captured live evidence for an interrupted run without opening a browser",
    )
    parser.add_argument("--run-id", help="Optional run ID for the Agent 4 replay fixture")
    parser.add_argument(
        "--upstream-fixture-run-id",
        help="Copy validated Agent 1–3 artifacts from an earlier run into a new standard replay run",
    )
    parser.add_argument("--live", action="store_true", help="Attempt live mode (requires real credentials)")
    parser.add_argument("--story", default="KEY-1", help="Story key for manual-input replay mode")
    parser.add_argument("--jira-issue", help="Fetch this Jira issue and use it as the analysis source")
    parser.add_argument("--summary", default="IRCTC Air flight search and validation", help="Story summary")
    parser.add_argument("--description", default="", help="Story description")
    parser.add_argument("--acceptance-criterion", action="append", default=[], help="Acceptance criterion; repeatable")
    parser.add_argument("--business-rule", action="append", default=[], help="Business rule; repeatable")
    parser.add_argument("--dependency", action="append", default=[], help="Requirement dependency; repeatable")
    parser.add_argument("--test-data-json", default="{}", help="JSON test data keyed by scenario or requirement ID")
    parser.add_argument("--use-openai", action="store_true", help="Use OpenAI for grounded Agents 1-3 drafting")
    args = parser.parse_args()

    if args.live:
        print("Live mode is disabled in this local baseline; use replay mode for safe execution.")
        return
    if args.agent4_replay_fixture:
        fixture_run_id = args.run_id or datetime.now().strftime("RUN-%Y%m%d-%H%M%S")
        result = run_agent4_replay_fixture(fixture_run_id, ROOT)
        print(f"Agent 4/5 replay fixture complete: {result['run_id']}.")
        print(f"Execution: {result['execution']['status']} ({result['execution']['execution_mode']}).")
        print(f"Artifacts: {json.dumps(result['artifacts'], sort_keys=True)}")
        return
    if args.agent4_live_one_way:
        live_run_id = args.run_id or datetime.now().strftime("RUN-%Y%m%d-%H%M%S")
        result = run_agent4_live_one_way(
            live_run_id,
            ROOT,
            source_replay_run_id=args.source_replay_run_id,
            resume_live_execution=args.resume_live_execution,
        )
        print(f"Agent 4/5/6 controlled live run complete: {result['run_id']}.")
        print(
            f"Test: {result['agent5_execution_report']['pytest_node_ids'][0]} | "
            f"Execution: {result['execution']['status']} "
            f"({result['execution']['execution_mode']}) | "
            f"Browser: {result['execution']['browser_version']} | "
            f"Exit code: {result['execution']['exit_code']}"
        )
        print(f"Artifacts: {json.dumps(result['artifacts'], sort_keys=True)}")
        return

    try:
        test_data = json.loads(args.test_data_json)
    except json.JSONDecodeError as error:
        parser.error(f"--test-data-json must be valid JSON: {error}")
    if not isinstance(test_data, dict):
        parser.error("--test-data-json must contain a JSON object")
    if args.jira_issue:
        result = run_jira_analysis(
            args.jira_issue,
            test_data=test_data,
            use_openai=args.use_openai,
        )
    else:
        result = run_replay(
            args.story,
            args.run_id,
            upstream_fixture_run_id=args.upstream_fixture_run_id,
            story_summary=args.summary,
            story_description=args.description,
            acceptance_criteria=args.acceptance_criterion,
            business_rules=args.business_rule,
            dependencies=args.dependency,
            test_data=test_data,
            use_openai=args.use_openai,
        )
    print(f"Replay complete for {result['story_id']} ({result['run_id']}).")
    print(f"Run artifacts saved under {ROOT / 'runs' / result['run_id']}")


if __name__ == "__main__":
    main()
