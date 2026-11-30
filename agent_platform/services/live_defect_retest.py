from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path, PurePosixPath
from typing import Any

from agent_platform.guardrails.input_validation import validate_run_id


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _local_file(root: Path, relative: str) -> Path:
    parts = PurePosixPath(relative)
    if not relative or "\\" in relative or ":" in relative or parts.is_absolute() or ".." in parts.parts:
        raise ValueError("Retest evidence must use run-local relative paths.")
    path = (root / relative).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Retest evidence is missing or outside its run directory.")
    return path


def _read_object(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError("Retest evidence must contain a JSON object.")
    return value


def verify_live_retest(
    runs_root: Path, source: dict[str, Any], defect: dict[str, Any],
    target_id: str, case_id: str,
) -> dict[str, Any]:
    """Verify existing evidence only; never execute a browser or contact Jira."""
    try:
        return _verify_live_retest(runs_root, source, defect, target_id, case_id)
    except (AttributeError, TypeError, KeyError, IndexError) as error:
        raise ValueError("Retest evidence has malformed or missing fields.") from error


def _verify_live_retest(
    runs_root: Path, source: dict[str, Any], defect: dict[str, Any],
    target_id: str, case_id: str,
) -> dict[str, Any]:
    target_id = validate_run_id(target_id)
    if target_id == source["run_id"]:
        raise ValueError("Select a separate, newer completed live run.")
    root = (runs_root / target_id).resolve()
    if not root.is_relative_to(runs_root.resolve()):
        raise ValueError("Retest run is outside the approved runs directory.")
    target_path = _local_file(root, "run.json")
    target_digest = _digest(target_path)
    target = _read_object(target_path)
    if target.get("run_id") != target_id or target.get("story_id") != source.get("story_id"):
        raise ValueError("Retest run must belong to the same story.")
    try:
        newer = datetime.fromisoformat(target["created_at"]) > datetime.fromisoformat(source["created_at"])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Both runs require valid comparable creation timestamps.") from error
    if not newer:
        raise ValueError("Retest must be newer than the original run.")
    execution = target.get("execution") or {}
    if target.get("mode") != "live" or execution.get("live_execution") is not True or execution.get("execution_mode") != "LIVE_BROWSER":
        raise ValueError("Only actual LIVE_BROWSER evidence can be linked as a live retest.")
    if target.get("status") not in {"COMPLETED_WITH_LIVE_EVIDENCE", "LIVE_EXECUTION_FAILED"} or execution.get("status") not in {"PASSED", "FAILED", "ERROR"}:
        raise ValueError("Retest execution is not complete.")
    if (target["status"] == "COMPLETED_WITH_LIVE_EVIDENCE") != (execution["status"] == "PASSED"):
        raise ValueError("Run lifecycle disagrees with retest execution status.")
    cases = [c for c in target.get("cases", []) if c.get("id") == case_id]
    if len(cases) != 1:
        raise ValueError("Select one existing test case from the retest run.")
    original_case = str((defect.get("original_failure") or {}).get("test_case_id") or defect.get("test_case_id") or "")
    data_preflight = (
        defect.get("failure_classification") == "BLOCKED_CASE_SCRIPT_MISMATCH"
        and defect.get("stage") == "Agent 4 live preflight"
        and defect.get("category") == "Data"
    )
    if original_case and original_case != case_id:
        raise ValueError("Retest case does not match the original failed test case.")
    if not original_case and not data_preflight:
        raise ValueError("This defect has no verified case mapping; automatic outcome inference is unavailable.")

    prefix = "agent5/live-reports/"
    manifest_path = _local_file(root, prefix + "evidence-manifest.json")
    manifest_digest = _digest(manifest_path)
    manifest = _read_object(manifest_path)
    if manifest.get("run_id") != target_id or manifest.get("evidence_classification") != "LIVE" or manifest.get("live_execution") is not True or manifest.get("execution_mode") != "LIVE_BROWSER":
        raise ValueError("Evidence manifest is not for this live run.")
    files = manifest.get("files")
    if not isinstance(files, dict) or not files:
        raise ValueError("Retest manifest has no checksummed evidence.")
    verified = {}
    for relative, digest in files.items():
        if not isinstance(relative, str) or not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise ValueError("Retest checksum entry is invalid.")
        path = _local_file(root, relative)
        if _digest(path) != digest:
            raise ValueError("Retest evidence checksum mismatch.")
        verified[relative] = path
    required = [prefix + name for name in ("execution-summary.json", "agent5-execution-report.json", "junit.xml")]
    if any(path not in verified for path in required):
        raise ValueError("Retest summary, report and JUnit must all be checksummed.")
    summary = _read_object(verified[required[0]])
    report = _read_object(verified[required[1]])
    for record in (summary, report):
        if record.get("run_id") != target_id or record.get("live_execution") is not True or record.get("execution_mode") != "LIVE_BROWSER":
            raise ValueError("Retest report identity or live classification disagrees.")
        if record.get("status") != execution.get("status") or record.get("exit_code") != execution.get("exit_code"):
            raise ValueError("Retest execution summary disagrees with the stored run.")
    if summary.get("execution_count") != 1 or summary.get("test_case_id") != case_id or manifest.get("test_case_id") != case_id:
        raise ValueError("Retest evidence must map to one actually executed case.")
    if report.get("executed_test_case_ids") != [case_id] or case_id in report.get("reused_without_execution", []):
        raise ValueError("Retest case was not actually executed.")
    if any(summary.get(flag) is not False for flag in ("booking_performed", "payment_performed", "credentials_entered")):
        raise ValueError("Retest evidence does not establish the safe public-only boundary.")
    results = report.get("test_case_results") or []
    if len(results) != 1 or results[0].get("test_case_id") != case_id:
        raise ValueError("Retest case result mapping is ambiguous.")
    result = results[0]
    stored_results = [r for r in execution.get("results", []) if r.get("test_case_id") == case_id]
    if stored_results != results:
        raise ValueError("Stored results disagree with the checksummed report.")
    node = str(result.get("pytest_node_id") or "")
    if node != summary.get("pytest_node_id") or report.get("pytest_node_ids") != [node] or "::" not in node:
        raise ValueError("Retest pytest node mapping disagrees.")
    xml = verified[required[2]].read_bytes()
    if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
        raise ValueError("Retest JUnit contains unsupported declarations.")
    try:
        tree = ET.fromstring(xml)
    except ET.ParseError as error:
        raise ValueError("Retest JUnit is malformed.") from error
    junit_cases = list(tree.iter("testcase"))
    if len(junit_cases) != 1:
        raise ValueError("JUnit must contain exactly one executed case.")
    junit_case = junit_cases[0]
    module, name = node.split("::", 1)
    expected_class = module.removesuffix(".py").replace("/", ".")
    if junit_case.get("name") != name or junit_case.get("classname") != expected_class:
        raise ValueError("JUnit case does not match the selected pytest node.")
    failed = junit_case.find("failure") is not None or junit_case.find("error") is not None
    skipped = junit_case.find("skipped") is not None
    passed = result.get("status") == "PASS" and not failed and not skipped
    if passed and (summary.get("status") != "PASSED" or summary.get("exit_code") != 0):
        raise ValueError("Passing result disagrees with execution status or exit code.")
    if result.get("status") == "PASS" and (failed or skipped):
        raise ValueError("Passing result disagrees with JUnit.")
    if failed and result.get("status") not in {"FAIL", "FAILED", "ERROR"}:
        raise ValueError("Failing JUnit disagrees with the reported case result.")
    if result.get("status") in {"FAIL", "FAILED", "ERROR"} and not failed:
        raise ValueError("Failing result disagrees with JUnit.")
    if passed and result.get("failure_classification") not in {None, "", "NONE"}:
        raise ValueError("Passing result still reports a failure classification.")
    suites = list(tree.iter("testsuite"))
    if len(suites) != 1 or int(suites[0].get("tests", "0")) != 1:
        raise ValueError("JUnit execution count disagrees with the selected case.")
    if bool(int(suites[0].get("failures", "0")) + int(suites[0].get("errors", "0"))) != failed or bool(int(suites[0].get("skipped", "0"))) != skipped:
        raise ValueError("JUnit suite totals disagree with its case outcome.")
    package_relative = str((target.get("artifacts") or {}).get("agent4_live_executable_zip") or "")
    package_prefix = f"runs/{target_id}/"
    if not package_relative.startswith(package_prefix):
        raise ValueError("Retest executable package is outside the run.")
    if _digest(_local_file(root, package_relative[len(package_prefix):])) != manifest.get("package_sha256"):
        raise ValueError("Retest executable package checksum mismatch.")

    # A passing unrelated check cannot close a source-data preflight defect.
    if data_preflight:
        from agent_platform.services.agent4_live_key6 import _evaluate_story_live_cases, _resolve_live_scope

        scope = _resolve_live_scope(target)
        eligible = _evaluate_story_live_cases(target, scope)
        if not any(c["test_case_id"] == case_id and c["eligible"] for c in eligible):
            raise ValueError("Retest case does not cover the source-backed public capability.")
    original_failure = (defect.get("original_failure") or {}).get("failure_classification") or defect.get("failure_classification")
    same_failure = bool(original_failure and result.get("failure_classification") == original_failure)
    outcome = "FIXED" if passed else "STILL_FAILING" if failed and same_failure else "INCONCLUSIVE"
    if _digest(target_path) != target_digest or _digest(manifest_path) != manifest_digest or any(_digest(path) != files[relative] for relative, path in verified.items()):
        raise ValueError("Retest evidence changed during validation; retry with stable artifacts.")
    return {
        "run_id": target_id, "mode": "LIVE", "result": outcome,
        "test_case_id": case_id, "pytest_node_id": node,
        "evidence_classification": "LIVE", "run_available": True,
        "manifest_path": f"runs/{target_id}/{prefix}evidence-manifest.json",
        "manifest_sha256": manifest_digest, "target_run_sha256": target_digest,
        "verified_files": len(verified), "package_sha256": manifest["package_sha256"],
        "scope": "Selected case only; no full-story or unrelated-agent fix is inferred.",
    }
