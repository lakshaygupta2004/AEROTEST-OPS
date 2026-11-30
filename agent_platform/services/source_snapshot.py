from __future__ import annotations

import hashlib
import json
from typing import Any


def _checksum(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def requirement_change_manifest(
    previous_requirements: list[dict[str, Any]] | None,
    current_requirements: list[dict[str, Any]],
    *,
    baseline_run_id: str | None = None,
) -> dict[str, Any]:
    """Diff requirements by stable ID and semantic content."""
    previous = previous_requirements or []

    def identity(item: dict[str, Any]) -> str:
        return str(item.get("id") or "").strip()

    def digest(item: dict[str, Any]) -> str:
        comparable = {
            "requirement_type": item.get("requirement_type"),
            "description": item.get("description"),
            "source": item.get("source"),
            "classification": item.get("classification"),
            "source_lineage": item.get("source_lineage", []),
        }
        return _checksum(comparable)

    previous_by_id = {identity(item): item for item in previous if identity(item)}
    current_by_id = {identity(item): item for item in current_requirements if identity(item)}
    records = []
    for uid in dict.fromkeys([*current_by_id, *previous_by_id]):
        if uid not in previous_by_id:
            status = "ADDED"
        elif uid not in current_by_id:
            status = "RETIRED"
        elif digest(previous_by_id[uid]) == digest(current_by_id[uid]):
            status = "UNCHANGED"
        else:
            status = "MODIFIED"
        records.append({
            "requirement_id": uid,
            "status": status,
            "description": (current_by_id.get(uid) or previous_by_id.get(uid) or {}).get("description", ""),
        })

    impacted = [
        item["requirement_id"] for item in records
        if item["status"] in {"ADDED", "MODIFIED"}
    ]
    reused = [
        item["requirement_id"] for item in records
        if item["status"] == "UNCHANGED"
    ]
    return {
        "schema_version": 1,
        "baseline_run_id": baseline_run_id,
        "requirements": records,
        "impacted_requirement_ids": impacted,
        "reused_without_reprocessing": reused,
    }


def requirements_to_process(
    previous_requirements: list[dict[str, Any]] | None,
    current_requirements: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    manifest = requirement_change_manifest(previous_requirements, current_requirements)
    impacted = set(manifest["impacted_requirement_ids"])
    return [
        item for item in current_requirements
        if str(item.get("id") or "").strip() in impacted
    ]


def build_source_snapshot(
    run_id: str,
    story_id: str,
    source_issue: dict[str, Any] | None,
    source_input: dict[str, Any],
    sections: dict[str, Any],
    requirements: list[dict[str, Any]],
    baseline_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Capture source and generated output hashes without asserting a validated baseline."""
    issue = {
        key: source_issue.get(key)
        for key in (
            "key", "summary", "raw_description", "description", "acceptance_criteria",
            "business_rules", "dependencies", "additional_requirement_fields",
        )
    } if source_issue is not None else None
    criteria = [
        {"source_number": item.get("source_number"), "text": item.get("text")}
        for item in sections.get("acceptance_criteria", [])
    ]
    rules = [
        {"source_number": item.get("source_number"), "text": item.get("text")}
        for item in sections.get("business_rules", [])
    ]
    payload = {
        "schema_version": "1.0",
        "run_id": run_id,
        "story_id": story_id,
        "source_kind": "jira" if issue is not None else "manual",
        "checksums": {
            "jira_issue_sha256": _checksum(issue) if issue is not None else None,
            "source_input_sha256": _checksum(source_input),
            "requirements_sha256": _checksum(requirements),
            "acceptance_criteria_sha256": _checksum(criteria),
            "business_rules_sha256": _checksum(rules),
        },
        "acceptance_criteria": criteria,
        "business_rules": rules,
        "comparison_status": "NOT_PERFORMED",
        "comparison_reason": (
            "A validated baseline and incremental change-impact workflow are not yet available."
        ),
    }
    if baseline_snapshot is not None:
        previous_requirements = baseline_snapshot.get("requirements", [])
        manifest = requirement_change_manifest(
            previous_requirements,
            requirements,
            baseline_run_id=baseline_snapshot.get("run_id"),
        )
        payload["comparison_status"] = "PERFORMED"
        payload["comparison_reason"] = (
            "Compared stable requirement IDs and semantic content with the baseline snapshot."
        )
        payload["requirement_change_manifest"] = manifest
    else:
        payload["requirement_change_manifest"] = requirement_change_manifest(
            None, requirements, baseline_run_id=None
        )
    payload["requirements"] = requirements
    return payload
