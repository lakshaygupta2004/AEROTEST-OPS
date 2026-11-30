from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
from typing import Any
from zipfile import ZIP_DEFLATED, ZipFile

from jinja2 import Environment, FileSystemLoader, select_autoescape

from agent_platform.guardrails.input_validation import validate_run_id
from agent_platform.services.artifact_publication import (
    PUBLIC_PREBOOKING_ARTIFACTS,
    PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS,
)
from agent_platform.services.workbook_service import AgentWorkbookService, mysql_evidence_snapshot


_REPORT_ARTIFACTS = (
    "requirements",
    "scenarios",
    "test_cases",
    "agent4_plan",
    "agent4_exclusions",
    "agent4_handoff",
    "agent4_decision",
    "agent4_plan_zip",
    "agent4_executable_zip",
    "agent4_live_plan_zip",
    "agent4_live_executable_zip",
    "agent4_live_handoff",
    "agent4_live_locator_validation",
    "locator_registry",
    "locator_evidence_screenshot",
    "locator_discovery",
    "agent5_execution_report",
    "pytest_html",
    "junit_xml",
    "automation_log",
    "console_output",
    "execution_summary",
    "evidence_manifest",
    "live_search_screenshot",
    "live_search_form_screenshot",
    "live_browser_metadata",
    "agent6_execution_report",
    "rtm",
    "rtm_excel",
    "executive_summary",
    "mysql_evidence_verification",
    *PUBLIC_PREBOOKING_ARTIFACTS,
)
_PACK_ARTIFACTS = (
    "requirements",
    "scenarios",
    "test_cases",
    "agent4_plan",
    "agent4_exclusions",
    "agent4_handoff",
    "agent4_decision",
    "agent4_plan_zip",
    "agent4_executable_zip",
    "agent4_live_plan_zip",
    "agent4_live_executable_zip",
    "agent4_live_handoff",
    "agent4_live_locator_validation",
    "locator_registry",
    "agent5_execution_report",
    "pytest_html",
    "junit_xml",
    "automation_log",
    "console_output",
    "execution_summary",
    "evidence_manifest",
    "agent6_execution_report",
    "live_search_screenshot",
    "live_search_form_screenshot",
    "locator_evidence_screenshot",
    "live_browser_metadata",
    "rtm",
    "rtm_excel",
    "executive_summary",
    "agent_workbook",
    "mysql_evidence_verification",
    *PUBLIC_PREBOOKING_ARTIFACTS,
)
_SECRET_PATTERN = re.compile(
    r"(?i)\b(api[_ -]?key|token|password|secret)\b"
    r"(\s*[:=]\s*|\s+)(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")
_OPENAI_KEY_PATTERN = re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b")
_AUTH_HEADER_PATTERN = re.compile(r"(?im)^\s*(authorization|cookie)\s*[:=].*$")


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(dir=path.parent, prefix=".extent-", suffix=".tmp")
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path.name}")
    return value


def _safe_run_artifact(root: Path, run_id: str, raw_path: Any) -> Path | None:
    if not isinstance(raw_path, str) or not raw_path:
        return None
    path = (root / raw_path).resolve()
    run_root = (root / "runs" / run_id).resolve()
    if not path.is_relative_to(run_root):
        raise ValueError("A registered report input is outside the run directory")
    return path if path.is_file() else None


def _artifact_source(root: Path, run_id: str, run: dict[str, Any], key: str) -> Path | None:
    raw_path = (run.get("artifacts") or {}).get(key)
    path = _safe_run_artifact(root, run_id, raw_path)
    if path is not None:
        return path
    return _safe_run_artifact(root, run_id, ((run.get("execution") or {}).get("artifacts") or {}).get(key))


def _report_output_directory(
    root: Path,
    run_id: str,
    run: dict[str, Any],
) -> Path:
    output_root = (root / "outputs" / run_id).resolve()
    execution_classification = str(
        (run.get("execution") or {}).get("evidence_classification") or ""
    ).upper()
    if execution_classification not in {"LIVE", "REPLAY"}:
        return output_root

    registry = run.get("artifact_registry") or {}
    previous_entry = registry.get("extent_report")
    previous_path: Path | None = None
    if isinstance(previous_entry, dict) and previous_entry.get("path"):
        previous_raw_path = previous_entry["path"]
        if not isinstance(previous_raw_path, str):
            raise ValueError("Extent report path is invalid")
        previous_path = (root / previous_raw_path).resolve()
        if not previous_path.is_relative_to(output_root):
            raise ValueError("Extent report path is not in the run's approved output directory")

    manifest_path = output_root / "checksums.json"
    manifest_entries: list[dict[str, Any]] = []
    if manifest_path.exists():
        manifest_entries = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(manifest_entries, list) or any(
            not isinstance(item, dict) for item in manifest_entries
        ):
            raise ValueError("Outputs checksum manifest is invalid")

    if previous_path is not None:
        previous_relative = previous_path.relative_to(output_root).as_posix()
        if (
            previous_path.parent != output_root
            and previous_path.parent.name == execution_classification
        ):
            return previous_path.parent
        if any(
            item.get("relative_path") == previous_relative
            and item.get("classification") == execution_classification
            for item in manifest_entries
        ):
            return previous_path.parent

    report_name = "AEROTEST_OPS_Extent_Report.html"
    prior_classes = {
        item.get("classification")
        for item in manifest_entries
        if item.get("relative_path") in {
            report_name,
            previous_path.relative_to(output_root).as_posix() if previous_path else "",
        }
    }
    if any(value != execution_classification for value in prior_classes):
        return output_root / execution_classification

    if (
        isinstance(previous_entry, dict)
        and previous_entry.get("evidence_classification") != execution_classification
    ):
        return output_root / execution_classification
    return output_root


def _status(value: Any) -> str:
    normalized = str(value or "").strip().upper().replace(" ", "_")
    if normalized in {"PASS", "PASSED", "SUCCESS", "COMPLETED"}:
        return "PASS"
    if normalized in {"FAIL", "FAILED", "ERROR"}:
        return "FAIL"
    if normalized in {"SKIP", "SKIPPED"}:
        return "SKIP"
    return normalized


class _TextParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.text: list[str] = []
        self.title = ""
        self._in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "title":
            self._in_title = True

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        self.text.append(data)
        if self._in_title:
            self.title += data


class ExtentReportService:
    """Build evidence-backed Agent 6 HTML reports and a curated report pack."""

    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()
        self.template_dir = Path(__file__).resolve().parents[2] / "ui" / "templates"

    def generate(self, run_id: str, run: dict[str, Any], rtm: dict[str, Any]) -> dict[str, Any] | None:
        run_id = validate_run_id(run_id)
        run_root = self.root / "runs" / run_id
        summary_path = _artifact_source(self.root, run_id, run, "execution_summary")
        junit_path = _artifact_source(self.root, run_id, run, "junit_xml")
        if summary_path is None or junit_path is None:
            return None

        summary = _read_json(summary_path)
        if summary.get("run_id") != run_id:
            raise ValueError("Execution summary run ID does not match the requested run")
        junit_results = self._read_junit(junit_path)
        if not junit_results:
            run.setdefault("report", {})["extent_report_status"] = "NOT_AVAILABLE"
            run["report"]["extent_report_reason"] = "JUnit contains no testcases."
            return None
        summary_status = _status(summary.get("status"))
        failed_results = any(item["status"] in {"FAIL", "ERROR"} for item in junit_results)
        if summary_status == "PASS" and failed_results:
            raise ValueError("Execution summary reports a pass but JUnit contains a failure")
        if summary_status == "FAIL" and not failed_results:
            raise ValueError("Execution summary reports a failure but JUnit has no failed testcase")

        execution = run.get("execution") or {}
        run_execution_status = _status(execution.get("status"))
        if (
            summary_status in {"PASS", "FAIL"}
            and run_execution_status in {"PASS", "FAIL"}
            and summary_status != run_execution_status
        ):
            raise ValueError("Run execution status does not match execution-summary.json")
        self._validate_mode(run, summary)
        self._validate_evidence_manifest(run_id, run)
        results = self._map_test_results(run, summary, junit_results)
        if not results:
            raise ValueError("Extent report requires at least one mapped, validated test result")

        generated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        report_data = self._report_data(run_id, run, rtm, summary, results, generated_at)
        report_data["report_generated_at"] = generated_at
        output_dir = _report_output_directory(
            self.root, run_id, run,
        )
        report_path = output_dir / "AEROTEST_OPS_Extent_Report.html"
        environment = Environment(
            loader=FileSystemLoader(str(self.template_dir)),
            autoescape=select_autoescape(("html", "xml")),
        )
        template = environment.get_template("extent_report.html")
        rendered = template.render(**report_data).encode("utf-8")
        _atomic_write(report_path, rendered)
        self._validate_html(report_path, len(results))

        run_copy = run_root / "reports" / report_path.name
        _atomic_write(run_copy, rendered)
        report_relative = report_path.relative_to(self.root).as_posix()
        registry_entry = {
            "path": report_relative,
            "sha256": _sha256(report_path),
            "size_bytes": report_path.stat().st_size,
            "generated_at": generated_at,
            "validated": True,
            "validated_result_count": len(results),
            "evidence_classification": report_data["evidence_classification"],
        }
        run.setdefault("artifacts", {})["extent_report"] = report_relative
        run.setdefault("artifact_registry", {})["extent_report"] = registry_entry
        self._add_report_to_manifest(run_id, run, report_path, report_relative, registry_entry["sha256"])
        run.setdefault("report", {})["extent_report_status"] = "AVAILABLE"
        run["report"]["extent_report_sha256"] = registry_entry["sha256"]
        run["report"]["validated_result_count"] = len(results)
        return registry_entry

    def add_workbook_and_pack(
        self,
        run_id: str,
        run: dict[str, Any],
        rtm: dict[str, Any],
        report: dict[str, Any],
    ) -> dict[str, Any] | None:
        run_id = validate_run_id(run_id)
        extent_entry = (run.get("artifact_registry") or {}).get("extent_report")
        if not isinstance(extent_entry, dict) or not extent_entry.get("validated"):
            return None

        report["extent_report"] = {
            "path": extent_entry["path"],
            "sha256": extent_entry["sha256"],
            "validated_result_count": extent_entry["validated_result_count"],
            "evidence_classification": extent_entry["evidence_classification"],
        }
        report_path = (self.root / extent_entry["path"]).resolve()
        output_root = (self.root / "outputs" / run_id).resolve()
        if not report_path.is_relative_to(output_root) or not report_path.is_file():
            raise ValueError("Extent report path is not in the run's approved output directory")
        expected_pack = report_path.parent / "AEROTEST_OPS_Report_Pack.zip"
        expected_pack_relative = expected_pack.relative_to(self.root).as_posix()
        run.setdefault("artifacts", {})["report_pack"] = expected_pack_relative
        run.setdefault("artifact_registry", {})["report_pack"] = {
            "path": expected_pack_relative,
            "pending_validation": True,
            "evidence_classification": extent_entry["evidence_classification"],
        }
        workbook_report = dict(report)
        if not isinstance(workbook_report.get("summary"), dict):
            workbook_report["summary"] = {
                "requirement_count": len(run.get("requirements") or []),
                "scenario_count": len(run.get("scenarios") or []),
                "test_case_count": len(run.get("cases") or []),
            }
        workbook_path = AgentWorkbookService().generate(
            run_id, self.root / "runs", run, rtm, workbook_report,
        )
        workbook_relative = workbook_path.relative_to(self.root).as_posix()
        run.setdefault("artifacts", {})["agent_workbook"] = workbook_relative
        run.setdefault("artifact_registry", {})["agent_workbook"] = {
            "path": workbook_relative,
            "sha256": _sha256(workbook_path),
            "size_bytes": workbook_path.stat().st_size,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "validated": True,
        }

        pack_path = self._create_report_pack(run_id, run, extent_entry)
        pack_relative = pack_path.relative_to(self.root).as_posix()
        pack_entry = {
            "path": pack_relative,
            "sha256": _sha256(pack_path),
            "size_bytes": pack_path.stat().st_size,
            "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "validated": True,
            "evidence_classification": extent_entry["evidence_classification"],
        }
        run["artifacts"]["report_pack"] = pack_relative
        run["artifact_registry"]["report_pack"] = pack_entry
        return pack_entry

    def _read_junit(self, path: Path) -> list[dict[str, Any]]:
        root = ET.parse(path).getroot()
        testcases = [root] if root.tag.endswith("testcase") else list(root.iter("testcase"))
        results: list[dict[str, Any]] = []
        for index, testcase in enumerate(testcases, start=1):
            failure = testcase.find("failure")
            error = testcase.find("error")
            skipped = testcase.find("skipped")
            status = "FAIL" if failure is not None else "ERROR" if error is not None else "SKIP" if skipped is not None else "PASS"
            detail_node = failure if failure is not None else error if error is not None else skipped
            results.append({
                "name": testcase.get("name", f"JUnit testcase {index}"),
                "classname": testcase.get("classname", ""),
                "duration": testcase.get("time", ""),
                "status": status,
                "detail": detail_node.get("message", "") if detail_node is not None else "",
            })
        return results

    @staticmethod
    def _validate_mode(run: dict[str, Any], summary: dict[str, Any]) -> None:
        mode = str(summary.get("execution_mode") or (run.get("execution") or {}).get("execution_mode") or "").upper()
        summary_live = summary.get("live_execution")
        execution_live = (run.get("execution") or {}).get("live_execution")
        if mode in {"LIVE", "LIVE_BROWSER"} and (summary_live is not True or execution_live is False):
            raise ValueError("Live execution metadata is inconsistent")
        if mode == "REPLAY_BROWSER_MOCK" and (summary_live is True or execution_live is True):
            raise ValueError("Replay execution cannot be labelled live")
        classification = str(
            summary.get("evidence_classification")
            or (run.get("execution") or {}).get("evidence_classification")
            or ""
        ).upper()
        if mode in {"LIVE", "LIVE_BROWSER"} and classification not in {"", "LIVE", "MIXED"}:
            raise ValueError("Live execution has an incompatible evidence classification")
        if mode == "REPLAY_BROWSER_MOCK" and classification not in {"", "REPLAY", "MIXED"}:
            raise ValueError("Replay execution has an incompatible evidence classification")

    def _validate_evidence_manifest(self, run_id: str, run: dict[str, Any]) -> None:
        manifest_path = _artifact_source(self.root, run_id, run, "evidence_manifest")
        if manifest_path is None:
            return
        manifest = _read_json(manifest_path)
        files = manifest.get("files", {})
        if not isinstance(files, dict):
            raise ValueError("Evidence manifest has an invalid files map")
        run_root = (self.root / "runs" / run_id).resolve()
        for relative, expected_hash in files.items():
            if not isinstance(relative, str) or not isinstance(expected_hash, str):
                raise ValueError("Evidence manifest contains an invalid entry")
            path = (run_root / relative).resolve()
            if not path.is_relative_to(run_root) or not path.is_file():
                raise ValueError(f"Evidence manifest file is missing or unsafe: {relative}")
            if _sha256(path) != expected_hash:
                raise ValueError(f"Evidence manifest checksum mismatch: {relative}")

    @staticmethod
    def _map_test_results(
        run: dict[str, Any],
        summary: dict[str, Any],
        junit_results: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        case_results: list[dict[str, Any]] = []
        for source in (
            summary.get("test_case_results"),
            (run.get("execution") or {}).get("results"),
        ):
            if isinstance(source, list):
                case_results.extend(item for item in source if isinstance(item, dict))
        case_ids = [
            str(item.get("test_case_id") or item.get("case_id") or "")
            for item in case_results
        ]
        case_ids.extend(str(item) for item in summary.get("executed_test_case_ids", []) if item)
        case_map = {
            str(case.get("id") or case.get("test_case_id") or ""): case
            for case in run.get("cases", [])
            if isinstance(case, dict)
        }
        case_lookup: dict[str, dict[str, Any]] = {}
        for item in case_results:
            case_id = str(item.get("test_case_id") or item.get("case_id") or "")
            if case_id:
                case_lookup[case_id] = item
        if len(junit_results) == 1 and not any(case_ids):
            single_id = str(summary.get("test_case_id") or "")
            if single_id:
                case_ids = [single_id]
        results: list[dict[str, Any]] = []
        for index, junit in enumerate(junit_results):
            haystack = f"{junit['name']} {junit['classname']}"
            case_id = next((candidate for candidate in case_ids if candidate and candidate in haystack), "")
            if not case_id and len(junit_results) == 1:
                case_id = str(summary.get("test_case_id") or next((item for item in case_ids if item), ""))
            if not case_id and index < len(case_ids):
                case_id = case_ids[index]
            case = case_map.get(case_id, {})
            mapped_result = case_lookup.get(case_id, {})
            results.append({
                **junit,
                "test_case_id": case_id or junit["name"],
                "pytest_node_id": (
                    mapped_result.get("pytest_node_id")
                    or summary.get("pytest_node_id")
                    or ""
                ),
                "case": case,
                "execution_reason": mapped_result.get("execution_reason")
                or (run.get("execution") or {}).get("execution_reasons", {}).get(case_id, ""),
            })
        return results

    def _report_data(
        self,
        run_id: str,
        run: dict[str, Any],
        rtm: dict[str, Any],
        summary: dict[str, Any],
        results: list[dict[str, Any]],
        generated_at: str,
    ) -> dict[str, Any]:
        execution = run.get("execution") or {}
        automation = run.get("automation") or {}
        mode = str(summary.get("execution_mode") or execution.get("execution_mode") or "NOT_RECORDED").upper()
        execution_classification = str(
            summary.get("evidence_classification")
            or execution.get("evidence_classification")
            or ("LIVE" if summary.get("live_execution") is True else "REPLAY" if "REPLAY" in mode else "SYNTHETIC")
        ).upper()
        overall_classification = str(
            (run.get("report") or {}).get("evidence_classification")
            or execution_classification
        ).upper()
        if overall_classification not in {"LIVE", "REPLAY", "MIXED"}:
            overall_classification = execution_classification
        requirement_rows = [item for item in run.get("requirements", []) if isinstance(item, dict)]
        scenario_rows = [item for item in run.get("scenarios", []) if isinstance(item, dict)]
        case_rows = [item for item in run.get("cases", []) if isinstance(item, dict)]
        excluded = [
            item for item in (automation.get("intake") or {}).get("cases", [])
            if isinstance(item, dict) and item.get("status") == "EXCLUDED"
        ]
        evidence = []
        for key in _REPORT_ARTIFACTS:
            path = _artifact_source(self.root, run_id, run, key)
            if path is None:
                continue
            evidence.append({
                "key": key,
                "label": key.replace("_", " ").title(),
                "path": path.relative_to(self.root).as_posix(),
                "sha256": _sha256(path),
                "size_bytes": path.stat().st_size,
                "classification": _artifact_classification(
                    key, execution_classification, overall_classification,
                    run.get("agent_evidence_classification") or {},
                ),
            })
        screenshots = []
        for key in (
            "live_search_screenshot", "live_search_form_screenshot",
            "browser_screenshot", "execution_screenshot",
            *PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS,
        ):
            path = _artifact_source(self.root, run_id, run, key)
            if path is None or path.stat().st_size > 5 * 1024 * 1024:
                continue
            screenshots.append({
                "label": key.replace("_", " ").title(),
                "mime": "image/png",
                "data": base64.b64encode(path.read_bytes()).decode("ascii"),
                "sha256": _sha256(path),
            })
        log_content = ""
        for key in ("console_output", "automation_log"):
            path = _artifact_source(self.root, run_id, run, key)
            if path is not None:
                log_content = path.read_text(encoding="utf-8", errors="replace")[-20000:]
                break
        public_prebooking = execution.get("public_prebooking")
        if isinstance(public_prebooking, dict) and public_prebooking:
            # Supplemental checks are shown in the existing log section, not as test results.
            log_content += (
                "\n\nAuthorized public prebooking checks (supplemental; excluded from coverage)\n"
                + json.dumps(public_prebooking, indent=2, ensure_ascii=False)
            )
        mysql_evidence = mysql_evidence_snapshot(run)
        if mysql_evidence is not None:
            log_content += (
                "\n\nMySQL Evidence Verification (supplemental; excluded from coverage)\n"
                + json.dumps(mysql_evidence, indent=2, ensure_ascii=False)
            )
        log_content = _AUTH_HEADER_PATTERN.sub(r"\1: [REDACTED]", log_content)
        log_content = _SECRET_PATTERN.sub(r"\1\2[REDACTED]", log_content)
        log_content = _BEARER_PATTERN.sub(r"\1 [REDACTED]", log_content)
        log_content = _OPENAI_KEY_PATTERN.sub("[REDACTED]", log_content)

        package_key = next(
            (key for key in ("agent4_live_executable_zip", "agent4_executable_zip") if _artifact_source(self.root, run_id, run, key)),
            "",
        )
        package_path = _artifact_source(self.root, run_id, run, package_key) if package_key else None
        package_sha = _sha256(package_path) if package_path is not None else str(
            automation.get("package_sha256") or summary.get("package_sha256") or "Not recorded"
        )
        expected_package_sha = (
            automation.get("package_sha256")
            or summary.get("package_sha256")
            or (run.get("agent5_handoff") or {}).get("zip_sha256")
        )
        if package_path is not None and expected_package_sha and package_sha != expected_package_sha:
            raise ValueError("Executable package checksum does not match its stored metadata")
        defects_path = self.root / "runs" / run_id / "defects" / "pending.json"
        defects = list(execution.get("defects", [])) if isinstance(execution.get("defects"), list) else []
        if defects_path.is_file():
            loaded = json.loads(defects_path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                defects = loaded
            elif isinstance(loaded, dict):
                defects = loaded.get("defects", [loaded])
        metrics = (rtm.get("summary") or {}).get("metrics", {})
        run_results = execution.get("results", [])
        summary_result_count = summary.get("execution_count")
        if summary_result_count is None:
            summary_result_count = len(
                summary.get("test_case_results")
                or summary.get("executed_test_case_ids")
                or []
            )
        reconciliation = {
            "junit_count": len(results),
            "summary_count": summary_result_count or "Not recorded",
            "run_count": len(run_results) if isinstance(run_results, list) else "Not recorded",
            "status_consistency": "CONSISTENT",
            "discrepancies": [],
        }
        if isinstance(summary_result_count, int) and summary_result_count != len(results):
            reconciliation["discrepancies"].append(
                f"JUnit has {len(results)} testcase(s); execution summary records {summary_result_count}."
            )
        if isinstance(run_results, list) and run_results and len(run_results) != len(results):
            reconciliation["discrepancies"].append(
                f"JUnit has {len(results)} testcase(s); run.json records {len(run_results)} result(s)."
            )
        if reconciliation["discrepancies"]:
            reconciliation["status_consistency"] = "COUNT_DISCREPANCY"
        timeline = _agent_timeline(run, summary, generated_at)
        priority_counts = _counts(case_rows, "priority")
        testing_type_counts: dict[str, int] = {}
        for case in case_rows:
            testing_type = str(
                case.get("primary_testing_type")
                or case.get("testing_type")
                or case.get("category")
                or "Not recorded"
            )
            testing_type_counts[testing_type] = testing_type_counts.get(testing_type, 0) + 1
        agent_classes = run.get("agent_evidence_classification") or {}
        exclusions = [_exclusion_row(item) for item in excluded]
        return {
            "run_id": run_id,
            "story_id": run.get("story_id", "Not recorded"),
            "run_created_at": run.get("created_at", "Not recorded"),
            "run_status": run.get("status", "Not recorded"),
            "execution_status": summary.get("status", "Not recorded"),
            "execution_mode": mode,
            "evidence_classification": overall_classification,
            "execution_evidence_classification": execution_classification,
            "live_execution": summary.get("live_execution") is True,
            "execution_summary": summary,
            "results": results,
            "requirements": requirement_rows,
            "scenarios": scenario_rows,
            "cases": case_rows,
            "case_statuses": _counts(case_rows, "status"),
            "scenario_kinds": _counts(scenario_rows, "kind"),
            "exclusions": exclusions,
            "defects": defects,
            "metrics": metrics,
            "rtm_rows": [item for item in rtm.get("rows", []) if isinstance(item, dict)],
            "timeline": timeline,
            "agent_evidence_classification": agent_classes,
            "priority_counts": priority_counts,
            "testing_type_counts": testing_type_counts,
            "reconciliation": reconciliation,
            "automation_decision": automation.get("auto_approval_status", "Not recorded"),
            "locator_mode": automation.get("locator_verification_mode")
            or automation.get("locator_status", "Not recorded"),
            "evidence": evidence,
            "screenshots": screenshots,
            "log_content": log_content or "No execution log was recorded.",
            "package_sha256": package_sha,
            "package_path": package_key or "Not recorded",
            "browser": execution.get("browser") or summary.get("browser") or "Not recorded",
            "browser_version": execution.get("browser_version")
            or summary.get("browser_version")
            or _json_artifact_field(self.root, run_id, run, "live_browser_metadata", "browser_version")
            or "Not recorded",
            "python_version": summary.get("python_version")
            or execution.get("python_version")
            or automation.get("python_version")
            or "Not recorded",
            "operating_system": summary.get("operating_system")
            or execution.get("operating_system")
            or summary.get("platform")
            or "Not recorded",
            "python_environment_status": execution.get("python_environment_status")
            or summary.get("python_environment_status")
            or "Not recorded",
            "started_at": execution.get("started_at") or summary.get("started_at") or "Not recorded",
            "ended_at": execution.get("ended_at") or summary.get("ended_at") or "Not recorded",
            "duration": execution.get("duration") or summary.get("duration") or "Not recorded",
            "exit_code": summary.get("exit_code", execution.get("exit_code", "Not recorded")),
            "pytest_node_ids": summary.get("pytest_node_ids") or execution.get("pytest_node_ids", []),
            "evidence_manifest_sha256": next(
                (item["sha256"] for item in evidence if item["key"] == "evidence_manifest"),
                "Not recorded",
            ),
            "validated_result_count": len(results),
            "failure_count": sum(item["status"] in {"FAIL", "ERROR"} for item in results),
            "pass_count": sum(item["status"] == "PASS" for item in results),
            "skip_count": sum(item["status"] == "SKIP" for item in results),
        }

    def _add_report_to_manifest(
        self,
        run_id: str,
        run: dict[str, Any],
        report_path: Path,
        report_relative: str,
        report_sha: str,
    ) -> None:
        manifest_path = _artifact_source(self.root, run_id, run, "evidence_manifest")
        if manifest_path is None:
            return
        manifest = _read_json(manifest_path)
        files = manifest.setdefault("files", {})
        if not isinstance(files, dict):
            raise ValueError("Evidence manifest has an invalid files map")
        run_copy = self.root / "runs" / run_id / "reports" / report_path.name
        files[run_copy.relative_to(self.root / "runs" / run_id).as_posix()] = report_sha
        _atomic_write(manifest_path, (json.dumps(manifest, indent=2) + "\n").encode("utf-8"))
        if _sha256(run_copy) != report_sha:
            raise IOError("Extent report copy does not match its registered checksum")

    def _create_report_pack(
        self,
        run_id: str,
        run: dict[str, Any],
        extent_entry: dict[str, Any],
    ) -> Path:
        output_root = self.root / "outputs" / run_id
        files: dict[str, Path] = {}
        report_path = (self.root / extent_entry["path"]).resolve()
        if not report_path.is_relative_to(output_root.resolve()) or not report_path.is_file():
            raise ValueError("Extent report path is not in the run's approved output directory")
        output_dir = report_path.parent
        pack_path = output_dir / "AEROTEST_OPS_Report_Pack.zip"
        temporary = output_dir / ".AEROTEST_OPS_Report_Pack.tmp.zip"
        files[f"reports/{report_path.name}"] = report_path
        for key in _PACK_ARTIFACTS:
            path = _artifact_source(self.root, run_id, run, key)
            if path is None:
                continue
            relative = path.relative_to(self.root / "runs" / run_id).as_posix()
            if _unsafe_pack_path(relative):
                raise ValueError(f"Report pack contains an unsafe artifact path: {relative}")
            files[f"run/{relative}"] = path
        manifest = {
            "run_id": run_id,
            "evidence_classification": extent_entry["evidence_classification"],
            "files": {
                name: {"size_bytes": path.stat().st_size, "sha256": _sha256(path)}
                for name, path in files.items()
            },
        }
        output_dir.mkdir(parents=True, exist_ok=True)
        try:
            with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
                for archive_name, path in files.items():
                    archive.write(path, archive_name)
                archive.writestr("REPORT_PACK_MANIFEST.json", json.dumps(manifest, indent=2) + "\n")
            with ZipFile(temporary, "r") as archive:
                bad_entry = archive.testzip()
                if bad_entry:
                    raise IOError(f"Report pack archive failed integrity validation: {bad_entry}")
                if any(_unsafe_pack_path(name) for name in archive.namelist()):
                    raise ValueError("Report pack contains an unsafe archive path")
            os.replace(temporary, pack_path)
        finally:
            temporary.unlink(missing_ok=True)
        return pack_path

    @staticmethod
    def _validate_html(path: Path, result_count: int) -> None:
        parser = _TextParser()
        parser.feed(path.read_text(encoding="utf-8"))
        content = " ".join(parser.text)
        if not parser.title or "AEROTEST OPS" not in parser.title:
            raise ValueError("Extent report could not be reopened as valid HTML")
        if "Validated results" not in content or str(result_count) not in content:
            raise ValueError("Extent report does not contain its validated result count")


def _counts(items: list[dict[str, Any]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        value = str(item.get(field) or "Not recorded")
        counts[value] = counts.get(value, 0) + 1
    return counts


def _artifact_classification(
    key: str,
    execution_classification: str,
    overall_classification: str,
    agent_classes: dict[str, Any],
) -> str:
    agent_key = {
        "requirements": "agent1",
        "scenarios": "agent2",
        "test_cases": "agent3",
        "agent4_plan": "agent4",
        "agent4_exclusions": "agent4",
        "agent4_handoff": "agent4",
        "agent4_decision": "agent4",
        "agent4_plan_zip": "agent4",
        "agent4_executable_zip": "agent4",
        "agent4_live_plan_zip": "agent4",
        "agent4_live_executable_zip": "agent4",
        "agent4_live_handoff": "agent4",
        "agent4_live_locator_validation": "agent4",
        "agent5_execution_report": "agent5",
        "pytest_html": "agent5",
        "junit_xml": "agent5",
        "automation_log": "agent5",
        "console_output": "agent5",
        "execution_summary": "agent5",
        "agent6_execution_report": "agent6",
    }.get(key)
    if key in {"locator_registry", "locator_discovery", "locator_evidence_screenshot"}:
        return "DISCOVERY_EVIDENCE"
    if key in {"agent4_live_plan_zip", "agent4_live_executable_zip", "agent4_live_handoff"}:
        return "LIVE_PACKAGE"
    if key in {"agent4_plan_zip", "agent4_executable_zip", "agent4_plan", "agent4_handoff"}:
        return "REPLAY_PACKAGE"
    if agent_key:
        value = str(agent_classes.get(agent_key) or "").upper()
        if value in {"LIVE", "REPLAY", "DISCOVERY_EVIDENCE", "MIXED"}:
            return value
        if agent_key in {"agent1", "agent2", "agent3"}:
            return "REPLAY"
        if agent_key == "agent6":
            return overall_classification
        return execution_classification
    if key in {"rtm", "rtm_excel", "executive_summary", "agent_workbook"}:
        return overall_classification
    return execution_classification


def _agent_timeline(
    run: dict[str, Any],
    summary: dict[str, Any],
    report_generated_at: str,
) -> list[dict[str, str]]:
    automation = run.get("automation") or {}
    execution = run.get("execution") or {}
    timestamps = run.get("agent_timestamps") or {}
    agent_classes = run.get("agent_evidence_classification") or {}
    stages = [
        ("Agent 1 · Requirements", "COMPLETED" if run.get("requirements") else "NOT_STARTED",
         agent_classes.get("agent1", "REPLAY"), timestamps.get("agent1", "Not recorded")),
        ("Agent 2 · Scenarios", "COMPLETED" if run.get("scenarios") else "NOT_STARTED",
         agent_classes.get("agent2", "REPLAY"), timestamps.get("agent2", "Not recorded")),
        ("Agent 3 · Test cases", "COMPLETED" if run.get("cases") else "NOT_STARTED",
         agent_classes.get("agent3", "REPLAY"), timestamps.get("agent3", "Not recorded")),
        ("Agent 4 · Automation", automation.get("package_status")
         or automation.get("planning_status", "NOT_STARTED"),
         agent_classes.get("agent4", "Not recorded"),
         timestamps.get("agent4", "Not recorded")),
        ("Agent 5 · Execution", summary.get("status", "Not recorded"),
         agent_classes.get("agent5", summary.get("evidence_classification", "Not recorded")),
         " — ".join(str(value) for value in (
             execution.get("started_at") or summary.get("started_at") or "Not recorded",
             execution.get("ended_at") or summary.get("ended_at") or "Not recorded",
         ))),
        ("Agent 6 · Reporting", "AVAILABLE", agent_classes.get("agent6", "Not recorded"),
         report_generated_at),
    ]
    return [
        {
            "stage": stage,
            "status": str(status),
            "classification": str(classification),
            "timestamp": str(timestamp),
        }
        for stage, status, classification, timestamp in stages
    ]


def _exclusion_row(item: dict[str, Any]) -> dict[str, Any]:
    reasons = item.get("reasons") or item.get("exclusion_reasons") or []
    reason_codes: list[str] = []
    descriptions: list[str] = []
    actions: list[str] = []
    if isinstance(reasons, list):
        for reason in reasons:
            if not isinstance(reason, dict):
                descriptions.append(str(reason))
                continue
            if reason.get("code"):
                reason_codes.append(str(reason["code"]))
            if reason.get("reason"):
                descriptions.append(str(reason["reason"]))
            if reason.get("required_action"):
                actions.append(str(reason["required_action"]))
    code = item.get("reason_code") or item.get("reason") or ""
    if code and not reason_codes:
        reason_codes.append(str(code))
    description = item.get("reason_description") or item.get("exclusion_reason") or ""
    if description:
        descriptions.append(str(description))
    action = item.get("required_action") or item.get("remediation") or ""
    if action:
        actions.append(str(action))
    return {
        **item,
        "reason_code": "; ".join(reason_codes) or "Not recorded",
        "reason": "; ".join(descriptions) or "Not recorded",
        "required_action": "; ".join(actions) or "Not recorded",
    }


def _json_artifact_field(
    root: Path,
    run_id: str,
    run: dict[str, Any],
    artifact_key: str,
    field: str,
) -> Any:
    path = _artifact_source(root, run_id, run, artifact_key)
    if path is None:
        return None
    return _read_json(path).get(field)


def _unsafe_pack_path(value: str) -> bool:
    path = PurePosixPath(value)
    lowered = value.lower()
    return (
        path.is_absolute()
        or ".." in path.parts
        or "\\" in value
        or any(
            part.lower().startswith(".env")
            or part.lower() in {".venv", "__pycache__", "node_modules", "cache"}
            for part in path.parts
        )
        or any(token in lowered for token in ("credential", "secret", "browser-profile", "chrome-profile"))
    )
