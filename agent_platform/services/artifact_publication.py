from __future__ import annotations

import hashlib
import json
import os
import shutil
import tempfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from agent_platform.guardrails.input_validation import validate_run_id


PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS = (
    "live_fares_screenshot",
    "live_fare_retention_screenshot",
    "live_login_popup_screenshot",
    "live_results_restored_screenshot",
    "live_results_details_screenshot",
    "live_itinerary_selection_screenshot",
    "live_onward_fares_screenshot",
    "live_airline_filter_screenshot",
    "live_price_filter_screenshot",
    "live_prebooking_failure_screenshot",
)
PUBLIC_PREBOOKING_ARTIFACTS = (
    "public_prebooking_report",
    *PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS,
)


@dataclass(frozen=True)
class PublishedFile:
    run_id: str
    story_ids: list[str]
    classification: str
    status: str
    source_run_path: str
    published_path: str
    file_size: int
    sha256: str
    generated_timestamp: str | None
    source_modified_timestamp: str
    published_timestamp: str


@dataclass(frozen=True)
class PublicationReport:
    status: str
    files: list[PublishedFile]
    warnings: list[str]


def _digest(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _atomic_json(target: Path, payload: Any) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=target.parent, prefix=".publication-", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(payload, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


class ArtifactPublicationService:
    """Publish only explicitly registered, verified run artifacts."""

    GROUPS = {
        "evidence": ("evidence_manifest", "pytest_html", "junit_xml", "execution_summary",
                     "browser_screenshot", "live_browser_metadata", "locator_discovery_evidence",
                     "mysql_evidence_verification", *PUBLIC_PREBOOKING_ARTIFACTS),
        "logs": ("automation_log", "console_output", "execution_log", "agent_audit_log", "command_log"),
        "outputs": ("agent_workbook", "rtm_excel", "executive_summary",
                    "agent6_execution_report", "agent4_plan_zip", "agent4_executable_zip",
                    "agent4_live_plan_zip", "agent4_live_executable_zip",
                    "extent_report", "report_pack"),
    }

    @staticmethod
    def _published_relative_path(
        entry: dict[str, Any],
        root: Path,
        delivery_run_root: Path,
    ) -> str:
        published_path = entry.get("published_path")
        if not isinstance(published_path, str) or not published_path:
            return ""
        published = (root / published_path).resolve()
        if not published.is_relative_to(delivery_run_root):
            return ""
        return published.relative_to(delivery_run_root).as_posix()

    def publish(self, run_id: str, root: str | Path, run: dict[str, Any]) -> PublicationReport:
        run_id = validate_run_id(run_id)
        root = Path(root).resolve()
        run_root = (root / "runs" / run_id).resolve()
        if not run_root.is_dir() or run.get("run_id") != run_id:
            raise ValueError("Publication run root or run ID is invalid")
        artifacts = run.get("artifacts") or {}
        execution = run.get("execution") or {}
        execution_status = execution.get("status")
        execution_mode = execution.get("execution_mode")
        not_executed = (
            not execution.get("results")
            and execution.get("exit_code") is None
            and execution.get("live_execution") is not True
            and (
                execution_mode == "NOT_STARTED"
                or execution_status in {
                    "NOT_EXECUTED",
                    "NOT_EXECUTED_UNCHANGED",
                    "NOT_STARTED",
                    "PENDING",
                    "BLOCKED",
                    "NOT_ELIGIBLE",
                }
            )
        )
        plan_key = (
            "agent4_live_plan_zip"
            if artifacts.get("agent4_live_plan_zip")
            else "agent4_plan_zip"
        )
        executable_key = (
            "agent4_live_executable_zip"
            if artifacts.get("agent4_live_executable_zip")
            else "agent4_executable_zip"
        )
        public_prebooking = execution.get("public_prebooking") or {}
        prebooking_only = (
            isinstance(public_prebooking, dict)
            and public_prebooking.get("status") in {"FAILED", "BLOCKED_NO_INVENTORY"}
            and bool(artifacts.get("public_prebooking_report"))
            and not execution.get("results")
            and not artifacts.get("junit_xml")
            and not artifacts.get(executable_key)
        )
        required = (
            ("execution_log", "agent_workbook", "rtm_excel", "executive_summary")
            if not_executed
            else (
                "evidence_manifest", "pytest_html", "junit_xml", "automation_log",
                "console_output", "agent_workbook", "rtm_excel", "agent6_execution_report",
                plan_key, executable_key,
            )
        )
        if prebooking_only:
            # Early public-check failures can precede creation of an executable package.
            required = ("public_prebooking_report",)
        if ((run.get("artifact_registry") or {}).get("extent_report") or {}).get("validated"):
            required += ("extent_report", "report_pack")
        missing = [key for key in required if not artifacts.get(key)]
        if missing:
            raise ValueError(f"Mandatory publication artifacts are missing: {', '.join(missing)}")
        classification = execution.get("evidence_classification")
        if not classification:
            if not_executed:
                classification = "NOT_EXECUTED"
            elif execution.get("live_execution") is True and execution.get("execution_mode") in {"LIVE", "LIVE_BROWSER"}:
                classification = "LIVE"
            elif execution.get("execution_mode") == "REPLAY_BROWSER_MOCK" and execution.get("live_execution") is False:
                classification = "REPLAY"
            else:
                raise ValueError("Publication requires a verifiable evidence classification")
        if classification not in {"LIVE", "REPLAY", "NOT_EXECUTED"}:
            raise ValueError(f"Unsupported publication evidence classification: {classification}")
        if classification == "NOT_EXECUTED" and not not_executed:
            raise ValueError("NOT_EXECUTED publication requires a run without execution results")
        if execution.get("live_execution") is True and classification != "LIVE":
            raise ValueError("Live execution cannot be published as replay evidence")
        if execution.get("execution_mode") == "REPLAY_BROWSER_MOCK" and classification != "REPLAY":
            raise ValueError("Replay execution cannot be published as live evidence")
        previous_manifests: dict[str, list[dict[str, Any]]] = {}
        valid_classifications = {"LIVE", "REPLAY", "NOT_EXECUTED"}
        for group in self.GROUPS:
            delivery_root = (root / group).resolve()
            expected_run_root = delivery_root / run_id
            if not delivery_root.is_relative_to(root) or expected_run_root.resolve() != expected_run_root:
                raise ValueError(f"{group}: published run directory is outside its expected location")
            manifest_path = expected_run_root / "checksums.json"
            previous_manifests[group] = []
            if manifest_path.exists():
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                if (
                    not isinstance(manifest, list)
                    or any(
                        not isinstance(item, dict)
                        or item.get("classification") not in valid_classifications
                        for item in manifest
                    )
                ):
                    raise ValueError(f"Existing {group} manifest has a different or invalid classification")
                for item in manifest:
                    relative_path = item.get("relative_path")
                    if (
                        not isinstance(relative_path, str)
                        or not relative_path
                        or not isinstance(item.get("sha256"), str)
                    ):
                        raise ValueError(f"Existing {group} manifest has an invalid artifact record")
                    published = (expected_run_root / relative_path).resolve()
                    if (
                        not published.is_relative_to(expected_run_root)
                    ):
                        raise ValueError(f"Existing {group} manifest contains an unsafe path")
                previous_manifests[group] = manifest
        records: list[PublishedFile] = []
        warnings: list[str] = []
        for group, keys in self.GROUPS.items():
            for key in keys:
                raw = artifacts.get(key)
                if not raw:
                    if (not_executed or prebooking_only or key in PUBLIC_PREBOOKING_ARTIFACTS
                            or key == "mysql_evidence_verification"):
                        continue
                    warnings.append(f"{key}: not registered")
                    continue
                if not isinstance(raw, str):
                    raise ValueError(f"{key}: artifact path is not a string")
                source = (root / raw).resolve()
                approved_output_root = (root / "outputs" / run_id).resolve()
                is_report_output = (
                    key in {"extent_report", "report_pack"}
                    and source.is_relative_to(approved_output_root)
                )
                if not source.is_relative_to(run_root) and not is_report_output:
                    raise ValueError(f"{key}: source is outside the run root")
                if not source.is_file() or source.stat().st_size == 0:
                    raise FileNotFoundError(f"{key}: missing or empty artifact {source}")
                name = source.name
                if key == "agent_workbook":
                    name = f"AEROTEST_OPS_{run_id}_SIX_AGENT_WORKBOOK.xlsx"
                elif key == "rtm_excel":
                    name = f"AEROTEST_OPS_{run_id}_RTM.xlsx"
                destination = root / group / run_id / name
                if key == "browser_screenshot" or key in PUBLIC_PREBOOKING_SCREENSHOT_ARTIFACTS:
                    destination = root / group / run_id / "screenshots" / name
                delivery_root = (root / group).resolve()
                delivery_run_root = delivery_root / run_id
                relative_path = destination.relative_to(delivery_run_root).as_posix()
                previous_entry = next(
                    (
                        entry
                        for entry in previous_manifests[group]
                        if entry.get("relative_path") == relative_path
                    ),
                    None,
                )
                if (
                    previous_entry is not None
                    and previous_entry.get("classification") != classification
                ):
                    if previous_entry.get("sha256") == _digest(source):
                        warnings.append(
                            f"{key}: unchanged {previous_entry['classification']} artifact "
                            f"retained; not relabeled {classification}"
                        )
                        continue
                    if previous_entry.get("classification") != "NOT_EXECUTED":
                        destination = destination.parent / classification / destination.name
                if (not delivery_root.is_relative_to(root)
                        or not destination.resolve().is_relative_to(delivery_run_root)):
                    raise ValueError(f"{key}: published path is outside the delivery directory")
                destination.parent.mkdir(parents=True, exist_ok=True)
                checksum = _digest(source)
                replace_existing = not destination.exists()
                if destination.exists():
                    if not destination.is_file():
                        raise FileExistsError(f"Published artifact differs: {destination}")
                    existing_checksum = _digest(destination)
                    if existing_checksum != checksum:
                        relative_path = destination.relative_to(root / group / run_id).as_posix()
                        previous_entry = next(
                            (
                                entry
                                for entry in previous_manifests[group]
                                if entry.get("relative_path") == relative_path
                            ),
                            None,
                        )
                        if (
                            previous_entry is None
                            or previous_entry.get("sha256") != existing_checksum
                            or previous_entry.get("classification") not in {
                                classification,
                                "NOT_EXECUTED",
                            }
                            or (
                                previous_entry.get("classification") == "NOT_EXECUTED"
                                and classification not in {"LIVE", "REPLAY"}
                            )
                        ):
                            raise FileExistsError(f"Published artifact differs: {destination}")
                        replace_existing = True
                if replace_existing:
                    fd, temporary_name = tempfile.mkstemp(dir=destination.parent, prefix=".publication-")
                    os.close(fd)
                    temporary = Path(temporary_name)
                    try:
                        shutil.copyfile(source, temporary)
                        if _digest(temporary) != checksum:
                            raise IOError(f"Copy verification failed: {source}")
                        os.replace(temporary, destination)
                    finally:
                        temporary.unlink(missing_ok=True)
                records.append(PublishedFile(
                    run_id, [run.get("story_id", "")], classification,
                    run.get("status", ""), str(source.relative_to(root)),
                    str(destination.relative_to(root)), destination.stat().st_size, checksum,
                    None, datetime.fromtimestamp(source.stat().st_mtime, timezone.utc).isoformat(),
                    datetime.fromtimestamp(destination.stat().st_mtime, timezone.utc).isoformat(),
                ))
        for item in records:
            source = root / item.source_run_path
            destination = root / item.published_path
            if _digest(source) != item.sha256 or _digest(destination) != item.sha256:
                raise IOError(f"Publication verification failed: {destination}")
        for group in self.GROUPS:
            index_path = root / group / "index.json"
            delivery_run_root = (root / group / run_id).resolve()
            previous = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else []
            if not isinstance(previous, list):
                raise ValueError(f"Invalid publication index: {index_path}")
            group_records = [asdict(item) for item in records
                             if Path(item.published_path).parts[0] == group]
            run_root = root / group / run_id
            new_checksums = []
            for item in records:
                if Path(item.published_path).parts[0] != group:
                    continue
                new_checksums.append({
                    "relative_path": (root / item.published_path).relative_to(run_root).as_posix(),
                    "size_bytes": item.file_size,
                    "sha256": item.sha256,
                    "classification": item.classification,
                    "generated_at": item.generated_timestamp or item.source_modified_timestamp,
                    "source_path": Path(item.source_run_path).as_posix(),
                })
            replaced_paths = {item["relative_path"] for item in new_checksums}
            retained_checksums = []
            for entry in previous_manifests[group]:
                relative_path = entry["relative_path"]
                if relative_path in replaced_paths:
                    continue
                published = (run_root / relative_path).resolve()
                if not published.is_file() or _digest(published) != entry["sha256"]:
                    warnings.append(
                        f"{group}: unverified prior artifact omitted from the new manifest "
                        f"and left untouched: {relative_path}"
                    )
                    continue
                retained_checksums.append(entry)
            checksums = retained_checksums + new_checksums
            _atomic_json(run_root / "checksums.json", checksums)
            run_index_path = run_root / "index.json"
            previous_run_records = (
                json.loads(run_index_path.read_text(encoding="utf-8"))
                if run_index_path.exists()
                else []
            )
            if not isinstance(previous_run_records, list):
                raise ValueError(f"Invalid publication index: {run_index_path}")
            retained_paths = {entry["relative_path"] for entry in retained_checksums}
            replaced_published_paths = {
                item["published_path"] for item in group_records
            }
            retained_run_records = [
                entry
                for entry in previous_run_records
                if entry.get("published_path") not in replaced_published_paths
                and self._published_relative_path(entry, root, delivery_run_root) in retained_paths
            ]
            merged_group_records = retained_run_records + group_records
            allow_empty_group = (
                (not_executed and group == "evidence")
                or (prebooking_only and group in {"logs", "outputs"})
            )
            if not merged_group_records and not allow_empty_group:
                raise ValueError(f"No verified artifacts to publish for {group}")
            _atomic_json(run_index_path, merged_group_records)
            remaining = [entry for entry in previous if entry.get("run_id") != run_id]
            _atomic_json(index_path, remaining + merged_group_records)
        return PublicationReport(
            "PUBLICATION_COMPLETED_WITH_WARNINGS" if warnings else "PUBLICATION_COMPLETED",
            records, warnings,
        )
