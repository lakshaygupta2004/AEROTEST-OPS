from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Iterable


SEVERITIES = ("Unclassified", "Minor", "Major", "Critical")
DEFECT_CATEGORIES = (
    "Unclassified", "Functional", "Automation", "Integration", "Data",
    "Security", "Usability", "Other",
)
_SECRET_PATTERN = re.compile(
    r"(?i)\b(api[_ -]?key|token|password|secret|authorization|cookie)\b"
    r"(\s*[:=]\s*|\s+)(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_BEARER_PATTERN = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")


def sanitize_defect_text(value: Any) -> str:
    text = str(value or "").strip()
    text = _BEARER_PATTERN.sub("[REDACTED]", text)
    return _SECRET_PATTERN.sub(r"\1=[REDACTED]", text)


def load_defects(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise ValueError(f"Defect store must be a JSON list of objects: {path.name}")
    return data


def save_defects(path: Path, defects: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(defects, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    descriptor, temporary_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp",
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


class DefectService:
    """Manage a run's auditable, human-reviewed defect records."""

    EDITABLE_FIELDS = (
        "summary", "description", "category", "severity", "priority", "test_case_id",
    )
    TRANSITIONS = {
        "accept": ("pending", "approved", "ACCEPTED"),
        "reject": ("pending", "rejected", "REJECTED"),
        "ignore": ("pending", "ignored", "IGNORED"),
    }

    def __init__(self, items: list[dict[str, Any]] | None = None) -> None:
        self._items = list(items or [])

    @staticmethod
    def _now() -> str:
        return datetime.now(timezone.utc).isoformat(timespec="seconds")

    @staticmethod
    def _fingerprint(defect: dict[str, Any]) -> str:
        identity = {
            "story_id": str(defect.get("story_id") or "").upper(),
            "stage": str(defect.get("stage") or defect.get("source") or "").strip().casefold(),
            "test_case_id": str(defect.get("test_case_id") or "").upper(),
            "category": str(defect.get("category") or "Unclassified").strip().casefold(),
            "failure_key": str(
                defect.get("failure_key")
                or defect.get("failure_classification")
                or defect.get("summary")
                or ""
            ).strip().casefold(),
        }
        canonical = json.dumps(identity, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    @staticmethod
    def _safe_evidence(value: Any, run_id: str) -> list[str]:
        if not isinstance(value, list):
            return []
        safe: list[str] = []
        for item in value:
            raw = str(item or "").replace("\\", "/").strip()
            path = PurePosixPath(raw)
            if (
                raw
                and not path.is_absolute()
                and ".." not in path.parts
                and path.parts[:2] == ("runs", run_id)
            ):
                safe.append(path.as_posix())
        return list(dict.fromkeys(safe))

    @staticmethod
    def evidence_classification(run: dict[str, Any]) -> str:
        execution = run.get("execution") or {}
        execution_mode = str(execution.get("execution_mode") or "").upper()
        run_mode = str(run.get("mode") or "").upper()
        return str(
            execution.get("evidence_classification")
            or (run.get("report") or {}).get("evidence_classification")
            or (
                "LIVE" if execution.get("live_execution") is True
                or "LIVE" in execution_mode or run_mode == "LIVE"
                else "REPLAY" if "REPLAY" in execution_mode or run_mode == "REPLAY"
                else "NOT_RECORDED"
            )
        )

    @staticmethod
    def jira_action_recommendation(state: str) -> str:
        return {
            "PENDING_REVIEW": "Human review required before Jira creation.",
            "ACCEPTED": "Create Jira Bug after explicit human approval; no automatic Jira transition.",
            "REJECTED": "No Jira Bug should be created.",
            "IGNORED": "No Jira Bug should be created; record the reason internally.",
            "CREATED": "Optional manual Jira transition; automatic status synchronization is disabled.",
            "RETEST_REQUIRED": "Retest is inconclusive or pending; no automatic Jira transition.",
            "RETEST_PASSED": "Consider closing the linked Jira issue manually.",
            "RETEST_FAILED": "Recommend reopening or leaving the linked Jira issue Open manually.",
        }.get(state, "No automatic Jira transition is configured.")

    def list(self, items: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        source = items if items is not None else self._items
        return [dict(item) for item in source]

    def create_draft(self, defect: dict[str, Any], *, reviewer: str = "") -> dict[str, Any]:
        if not isinstance(defect, dict):
            raise ValueError("Defect draft must be an object.")
        draft = dict(defect)
        draft["summary"] = sanitize_defect_text(
            draft.get("summary") or draft.get("description"),
        )
        if not draft["summary"]:
            raise ValueError("Defect draft requires a summary or description.")
        draft["description"] = sanitize_defect_text(draft.get("description", ""))
        draft["category"] = str(draft.get("category") or "Unclassified").strip()
        draft["severity"] = str(draft.get("severity") or "Unclassified").strip()
        if draft["category"] not in DEFECT_CATEGORIES:
            raise ValueError("Defect category is invalid.")
        if draft["severity"] not in SEVERITIES:
            raise ValueError("Defect severity is invalid.")
        if len(draft["summary"]) > 200:
            raise ValueError("Defect summary must be 200 characters or fewer.")
        if len(draft["description"]) > 10000:
            raise ValueError("Defect description must be 10,000 characters or fewer.")
        draft["priority"] = sanitize_defect_text(draft.get("priority", ""))
        if len(draft["priority"]) > 30:
            raise ValueError("Defect priority must be 30 characters or fewer.")

        fingerprint = self._fingerprint(draft)
        for existing in self._items:
            if existing.get("fingerprint") == fingerprint:
                occurrences = existing.setdefault("occurrences", [])
                run_id = str(draft.get("run_id") or "")
                if run_id and run_id not in occurrences:
                    occurrences.append(run_id)
                    existing["version"] = int(existing.get("version", 1)) + 1
                return dict(existing)

        now = str(draft.get("created_at") or self._now())
        defect_id = str(draft.get("defect_id") or draft.get("id") or "")
        if not defect_id:
            defect_id = f"DEF-{fingerprint[:12].upper()}"
        run_id = str(draft.get("run_id") or "")
        draft.update({
            "defect_id": defect_id,
            "id": defect_id,
            "status": "PENDING_REVIEW",
            "jira_action_recommendation": self.jira_action_recommendation("PENDING_REVIEW"),
            "approval_status": "pending",
            "reviewer": reviewer.strip() if isinstance(reviewer, str) else "",
            "created_at": now,
            "updated_at": now,
            "version": int(draft.get("version", 1)),
            "fingerprint": fingerprint,
            "occurrences": [run_id] if run_id else [],
            "evidence": self._safe_evidence(draft.get("evidence"), run_id),
            "jira_sync_status": draft.get("jira_sync_status", "NOT_REQUESTED"),
        })
        draft["original_failure"] = {
            key: draft.get(key)
            for key in ("summary", "description", "failure_classification", "stage", "evidence")
        }
        draft["review_history"] = list(draft.get("review_history") or [])
        draft["approval_history"] = draft["review_history"]
        draft["review_history"].append({
            "action": "submitted",
            "reviewer": draft["reviewer"],
            "timestamp": now,
            "version": draft["version"],
        })
        self._items.append(draft)
        return dict(draft)

    def capture_run_failures(self, run: dict[str, Any]) -> list[dict[str, Any]]:
        run_id = str(run.get("run_id") or "")
        story_id = str(run.get("story_id") or "")
        execution = run.get("execution") or {}
        execution_stage = str(execution.get("failure_stage") or "Agent 5 Execution")
        evidence_classification = self.evidence_classification(run)
        artifacts = run.get("artifacts") or {}
        execution_artifacts = execution.get("artifacts") or {}
        evidence = [
            str(path)
            for path in (
                artifacts.get("execution_summary"),
                artifacts.get("junit_xml"),
                artifacts.get("console_output"),
                artifacts.get("public_prebooking_report"),
                artifacts.get("live_prebooking_failure_screenshot"),
                execution_artifacts.get("execution_summary"),
                execution_artifacts.get("junit_xml"),
                execution_artifacts.get("console_output"),
            )
            if path
        ]
        failures: list[dict[str, Any]] = []
        for record in run.get("agent_failures", []) or run.get("failure_records", []):
            if isinstance(record, dict):
                failures.append(dict(record))

        for item in execution.get("results", []) or []:
            if not isinstance(item, dict) or str(item.get("status", "")).upper() not in {
                "FAIL", "FAILED", "ERROR",
            }:
                continue
            test_case_id = str(item.get("test_case_id") or "")
            failure_key = str(item.get("failure_classification") or item.get("status") or "EXECUTION_FAILURE")
            failures.append({
                "stage": item.get("agent") or execution_stage,
                "category": "Automation",
                "failure_key": failure_key,
                "failure_classification": failure_key,
                "test_case_id": test_case_id,
                "summary": sanitize_defect_text(
                    item.get("summary") or f"{failure_key}: {test_case_id or story_id}",
                ),
                "description": item.get("error") or item.get("message") or item.get("details") or "",
                "severity": "Major",
                "evidence": evidence,
            })

        execution_status = str(execution.get("status") or "").upper()
        if execution_status in {"FAILED", "FAIL", "ERROR"} and not any(
            item.get("stage") == execution_stage for item in failures
        ):
            failure_key = str(execution.get("failure_classification") or execution_status)
            failures.append({
                "stage": execution_stage,
                "category": "Automation",
                "failure_key": failure_key,
                "failure_classification": failure_key,
                "summary": f"{failure_key}: agent execution failed",
                "description": execution.get("defect_assessment") or execution.get("error") or "",
                "severity": "Major",
                "evidence": evidence,
            })

        run_status = str(run.get("status") or "").upper()
        if (
            ("FAILED" in run_status or run_status.endswith("_ERROR"))
            and not run_status.startswith("BLOCKED")
            and execution_status not in {"FAILED", "FAIL", "ERROR"}
        ):
            stage = str(run.get("failed_stage") or run.get("failure_stage") or "Agent workflow")
            failure_key = str(run.get("failure_classification") or run_status)
            failures.append({
                "stage": stage,
                "category": "Integration" if "LIVE" in run_status else "Functional",
                "failure_key": failure_key,
                "failure_classification": failure_key,
                "summary": f"{stage} failed: {failure_key}",
                "description": run.get("failure_reason") or run.get("error") or "",
                "severity": "Major",
                "evidence": evidence,
            })

        created: list[dict[str, Any]] = []
        for failure in failures:
            record = {
                **failure,
                "run_id": run_id,
                "story_id": story_id,
                "evidence_classification": evidence_classification,
                "source": str(failure.get("source") or failure.get("stage") or "Agent workflow"),
                "category": failure.get("category") or "Unclassified",
            }
            created.append(self.create_draft(record))
        return created

    def edit_draft(
        self,
        defect_id: str,
        changes: dict[str, Any],
        *,
        editor: str = "",
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        draft = self._find(defect_id)
        self._check_version(draft, expected_version)
        if not editor.strip():
            raise ValueError("A human editor identity is required.")
        before: dict[str, Any] = {}
        after: dict[str, Any] = {}
        for field in self.EDITABLE_FIELDS:
            if field not in changes:
                continue
            value = sanitize_defect_text(changes[field])
            if field in {"summary", "category", "severity", "priority"} and not value:
                raise ValueError(f"Defect {field.replace('_', ' ')} is required.")
            if field == "severity" and value not in SEVERITIES:
                raise ValueError("Defect severity is invalid.")
            if field == "category" and value not in DEFECT_CATEGORIES:
                raise ValueError("Defect category is invalid.")
            if field == "summary" and len(value) > 200:
                raise ValueError("Defect summary must be 200 characters or fewer.")
            if field == "description" and len(value) > 10000:
                raise ValueError("Defect description must be 10,000 characters or fewer.")
            if field == "priority" and len(value) > 30:
                raise ValueError("Defect priority must be 30 characters or fewer.")
            before[field] = draft.get(field, "")
            after[field] = value
        if not after:
            raise ValueError("At least one editable defect field is required.")
        now = self._now()
        draft.update(after)
        draft["version"] = int(draft.get("version", 1)) + 1
        draft["updated_at"] = now
        draft.setdefault("review_history", []).append({
            "action": "edited",
            "reviewer": sanitize_defect_text(editor),
            "timestamp": now,
            "version": draft["version"],
            "before": before,
            "after": after,
        })
        draft["approval_history"] = draft["review_history"]
        return dict(draft)

    def transition(
        self,
        defect_id: str,
        action: str,
        reviewer: str,
        note: str = "",
        *,
        expected_version: int | None = None,
    ) -> dict[str, Any]:
        if action not in self.TRANSITIONS:
            raise ValueError("Defect lifecycle action is invalid.")
        reviewer = sanitize_defect_text(reviewer)
        if not reviewer:
            raise ValueError("A human reviewer identity is required.")
        draft = self._find(defect_id)
        self._check_version(draft, expected_version)
        source_state, approval_status, status = self.TRANSITIONS[action]
        current = str(draft.get("approval_status") or "pending").lower()
        if current == approval_status:
            return dict(draft)
        if current != source_state:
            raise ValueError(f"Cannot {action} a defect in the {current} state.")
        now = self._now()
        before = {
            "status": draft.get("status", "PENDING_REVIEW"),
            "approval_status": current,
        }
        after = {"status": status, "approval_status": approval_status}
        draft.update({
            "status": status,
            "jira_action_recommendation": self.jira_action_recommendation(status),
            "approval_status": approval_status,
            "reviewer": reviewer,
            "updated_at": now,
            "version": int(draft.get("version", 1)) + 1,
        })
        if action == "accept":
            draft["approved_at"] = now
        draft.setdefault("review_history", []).append({
            "action": action,
            "reviewer": reviewer,
            "note": sanitize_defect_text(note),
            "timestamp": now,
            "version": draft["version"],
            "before": before,
            "after": after,
        })
        draft["approval_history"] = draft["review_history"]
        return dict(draft)

    def record_rerun(
        self,
        defect_id: str,
        run_id: str,
        mode: str,
        result: str,
        *,
        test_case_id: str = "",
        error: str = "",
        run_available: bool = True,
    ) -> dict[str, Any]:
        if mode not in {"REPLAY", "LIVE"}:
            raise ValueError("Rerun mode must be REPLAY or LIVE.")
        if mode == "LIVE":
            raise ValueError("Live defect reruns require a separately authorized workflow.")
        if result not in {"FIXED", "STILL_FAILING", "INCONCLUSIVE"}:
            raise ValueError("Rerun outcome is invalid.")
        defect = self._find(defect_id)
        previous_status = str(defect.get("status") or "ACCEPTED")
        next_status = {
            "FIXED": "RETEST_PASSED",
            "STILL_FAILING": "RETEST_FAILED",
            "INCONCLUSIVE": "RETEST_REQUIRED",
        }[result]
        event = {
            "run_id": run_id,
            "timestamp": self._now(),
            "mode": mode,
            "result": result,
            "test_case_id": test_case_id or defect.get("test_case_id", ""),
            "run_available": run_available,
            "before": {"status": previous_status},
            "after": {"status": next_status},
        }
        if error:
            event["error"] = sanitize_defect_text(error)[:500]
        defect.setdefault("rerun_history", []).append(event)
        defect["rerun_outcome"] = result
        defect["status"] = next_status
        defect["jira_action_recommendation"] = self.jira_action_recommendation(
            defect["status"],
        )
        defect["updated_at"] = event["timestamp"]
        defect["version"] = int(defect.get("version", 1)) + 1
        defect.setdefault("review_history", []).append({
            "action": "rerun_recorded",
            **event,
            "version": defect["version"],
        })
        defect["approval_history"] = defect["review_history"]
        return dict(defect)

    def authorize_observation(
        self, defect_id: str, actor: str, expected_version: int,
    ) -> dict[str, Any]:
        defect = self._find(defect_id)
        self._check_version(defect, expected_version)
        if defect.get("approval_status") != "approved":
            raise ValueError("Only a human-accepted defect can receive retest or Jira status evidence.")
        if not sanitize_defect_text(actor):
            raise ValueError("A human requester identity is required.")
        return dict(defect)

    def link_live_retest(
        self, defect_id: str, source: dict[str, Any], runs_root: Path,
        target_run_id: str, case_id: str, actor: str, note: str,
        *, expected_version: int,
    ) -> dict[str, Any]:
        from agent_platform.services.live_defect_retest import verify_live_retest

        self.authorize_observation(defect_id, actor, expected_version)
        if not sanitize_defect_text(note):
            raise ValueError("Explain how the selected live case verifies this defect.")
        defect = self._find(defect_id)
        evidence = verify_live_retest(runs_root, source, defect, target_run_id, case_id)
        for event in defect.get("rerun_history", []):
            if event.get("mode") == "LIVE" and event.get("run_id") == target_run_id and event.get("test_case_id") == case_id:
                if event.get("manifest_sha256") != evidence["manifest_sha256"] or event.get("target_run_sha256") != evidence["target_run_sha256"]:
                    raise ValueError("Previously linked live evidence has changed; preserve and investigate the original evidence.")
                return dict(defect)
        next_status = {"FIXED": "RETEST_PASSED", "STILL_FAILING": "RETEST_FAILED", "INCONCLUSIVE": "RETEST_REQUIRED"}[evidence["result"]]
        event = {
            **evidence, "timestamp": self._now(), "reviewer": sanitize_defect_text(actor),
            "note": sanitize_defect_text(note), "action": "live_retest_linked",
            "before": {"status": defect["status"]}, "after": {"status": next_status},
            "version": int(defect.get("version", 1)) + 1,
        }
        defect.update({
            "status": next_status, "rerun_outcome": evidence["result"],
            "jira_action_recommendation": self.jira_action_recommendation(next_status),
            "updated_at": event["timestamp"], "version": event["version"],
        })
        defect.setdefault("rerun_history", []).append(dict(event))
        defect.setdefault("review_history", []).append(dict(event))
        defect["approval_history"] = defect["review_history"]
        return dict(defect)

    def record_jira_status(
        self, defect_id: str, actor: str, snapshot: dict[str, Any] | None,
        *, expected_version: int, error: str = "",
    ) -> dict[str, Any]:
        self.authorize_observation(defect_id, actor, expected_version)
        defect = self._find(defect_id)
        if not defect.get("jira_issue_key"):
            raise ValueError("No Jira issue is linked to this defect.")
        if not error and (not snapshot or snapshot.get("key") != defect["jira_issue_key"] or not snapshot.get("status")):
            raise ValueError("Jira status response does not match the linked issue.")
        before = {"jira_status_snapshot": defect.get("jira_status_snapshot"), "jira_status_read_state": defect.get("jira_status_read_state")}
        timestamp = self._now()
        if error:
            defect["jira_status_read_state"] = "FAILED"
            defect["jira_status_read_error"] = sanitize_defect_text(error)[:500]
        else:
            defect["jira_status_snapshot"] = {
                **(snapshot or {}), "observed_at": timestamp,
                "observed_by": sanitize_defect_text(actor),
            }
            defect["jira_status_read_state"] = "CURRENT"
            defect.pop("jira_status_read_error", None)
        defect["jira_status_checked_at"] = timestamp
        defect["version"] = int(defect.get("version", 1)) + 1
        defect["updated_at"] = timestamp
        defect.setdefault("review_history", []).append({
            "action": "jira_status_read_failed" if error else "jira_status_read",
            "timestamp": timestamp, "reviewer": sanitize_defect_text(actor),
            "version": defect["version"], "before": before,
            "after": {"jira_status_snapshot": defect.get("jira_status_snapshot"), "jira_status_read_state": defect["jira_status_read_state"]},
            "note": defect.get("jira_status_read_error", "Read-only; internal lifecycle unchanged."),
        })
        defect["approval_history"] = defect["review_history"]
        return dict(defect)

    def jira_issue(self, defect_id: str, issue_key: str, actor: str) -> dict[str, Any]:
        defect = self._find(defect_id)
        if defect.get("approval_status") != "approved":
            raise ValueError("Only a human-accepted defect can be synchronized to Jira.")
        if defect.get("jira_issue_key") and defect["jira_issue_key"] != issue_key:
            raise ValueError("A Jira issue is already linked to this defect.")
        now = self._now()
        previous_status = str(defect.get("status") or "ACCEPTED")
        status = "CREATED" if not defect.get("jira_issue_key") else previous_status
        defect.update({
            "jira_issue_key": issue_key,
            "jira_sync_status": "SYNCED",
            "jira_synced_at": now,
            "status": status,
            "jira_action_recommendation": self.jira_action_recommendation(status),
            "version": int(defect.get("version", 1)) + 1,
            "updated_at": now,
        })
        defect.pop("jira_sync_error", None)
        defect.setdefault("review_history", []).append({
            "action": "jira_created" if status == "CREATED" else "jira_updated",
            "reviewer": sanitize_defect_text(actor),
            "jira_issue_key": issue_key,
            "timestamp": now,
            "version": defect["version"],
            "before": {"status": previous_status},
            "after": {"status": status},
        })
        defect["approval_history"] = defect["review_history"]
        return dict(defect)

    def jira_sync_failed(self, defect_id: str, actor: str, error: str) -> dict[str, Any]:
        defect = self._find(defect_id)
        if defect.get("approval_status") != "approved":
            raise ValueError("Only a human-accepted defect can be synchronized to Jira.")
        now = self._now()
        defect["jira_sync_status"] = "FAILED_RETRYABLE"
        defect["jira_sync_error"] = sanitize_defect_text(error)[:500]
        defect["updated_at"] = now
        defect["version"] = int(defect.get("version", 1)) + 1
        defect.setdefault("review_history", []).append({
            "action": "jira_sync_failed",
            "reviewer": sanitize_defect_text(actor),
            "timestamp": now,
            "version": defect["version"],
            "error": defect["jira_sync_error"],
        })
        defect["approval_history"] = defect["review_history"]
        return dict(defect)

    def _find(self, defect_id: str) -> dict[str, Any]:
        for defect in self._items:
            if str(defect.get("defect_id") or defect.get("id") or "") == defect_id:
                return defect
        raise KeyError(f"Unknown defect: {defect_id}")

    @staticmethod
    def _check_version(defect: dict[str, Any], expected_version: int | None) -> None:
        if expected_version is not None and int(defect.get("version", 1)) != expected_version:
            raise ValueError("This defect was updated elsewhere. Reload it before saving.")

    def approve_draft(
        self, defect_id: str, reviewer: str, note: str = "",
        *, expected_version: int | None = None,
    ) -> dict[str, Any]:
        return self.transition(
            defect_id, "accept", reviewer, note, expected_version=expected_version,
        )

    def reject_draft(
        self, defect_id: str, reviewer: str, note: str = "",
        *, expected_version: int | None = None,
    ) -> dict[str, Any]:
        return self.transition(
            defect_id, "reject", reviewer, note, expected_version=expected_version,
        )

    def ignore_draft(
        self, defect_id: str, reviewer: str, note: str = "",
        *, expected_version: int | None = None,
    ) -> dict[str, Any]:
        return self.transition(
            defect_id, "ignore", reviewer, note, expected_version=expected_version,
        )

    def approved(self, items: Iterable[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        source = items if items is not None else self._items
        return [dict(item) for item in source if item.get("approval_status") == "approved"]

    def create(self, defect: dict[str, Any], *, reviewer: str) -> dict[str, Any]:
        """Compatibility entry point: only an explicit reviewer can accept a defect."""
        draft = self.create_draft(defect, reviewer=reviewer)
        return self.approve_draft(
            str(draft["defect_id"]),
            reviewer,
            str(defect.get("approval_note") or ""),
        )
