from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class RTMService:
    def generate(
        self,
        run_id: str,
        root: str | Path,
        requirements: list[dict[str, Any]],
        scenarios: list[dict[str, Any]],
        cases: list[dict[str, Any]],
        automation: dict[str, Any] | None = None,
        execution: dict[str, Any] | None = None,
    ) -> Path:
        target = Path(root) / run_id / "reports" / "rtm.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        automation = automation or {}
        execution = execution or {}
        results = {
            item.get("test_case_id"): str(item.get("status", "")).upper()
            for item in execution.get("results", [])
        }
        implemented_case_ids = set(automation.get("implemented_case_ids", []))
        evidence_case_ids = set(execution.get("evidence_case_ids", []))
        python_mappings = {
            item.get("test_case_id"): item
            for item in automation.get("python_test_mappings", [])
        }
        intake_by_id = {
            item.get("test_case_id"): item
            for item in automation.get("intake", {}).get("cases", [])
        }
        candidate_case_ids = {
            case["id"] for case in cases
            if intake_by_id.get(case["id"], {}).get("status") == "CANDIDATE_REQUIRES_REVIEW"
        }
        excluded_case_ids = {
            case["id"] for case in cases
            if intake_by_id.get(case["id"], {}).get("status") == "EXCLUDED"
        }
        rows = []
        for requirement in requirements:
            requirement_id = requirement["id"]
            scenario_ids = [
                scenario["id"]
                for scenario in scenarios
                if requirement_id in scenario.get("requirement_ids", [])
            ]
            linked_cases = [
                case
                for case in cases
                if requirement_id in case.get("requirement_ids", [])
            ]
            case_ids = [case["id"] for case in linked_cases]
            row_status = self._row_status(
                scenario_ids,
                linked_cases,
                results,
                implemented_case_ids,
                excluded_case_ids,
                intake_by_id,
            )
            rows.append(
                {
                    "requirement_id": requirement_id,
                    "requirement_type": requirement["requirement_type"],
                    "description": requirement["description"],
                    "scenario_ids": scenario_ids,
                    "test_case_ids": case_ids,
                    "coverage_status": row_status,
                    "mapping_covered": bool(case_ids),
                    "executable_design_covered": any(case.get("status") == "Ready" for case in linked_cases),
                    "automation_candidate_covered": bool(set(case_ids) & candidate_case_ids),
                    "candidate_test_case_ids": [
                        case_id for case_id in case_ids if case_id in candidate_case_ids
                    ],
                    "excluded_test_case_ids": [
                        case_id for case_id in case_ids if case_id in excluded_case_ids
                    ],
                    "automation_exclusion_reason_codes": {
                        case_id: [
                            reason.get("code")
                            for reason in intake_by_id.get(case_id, {}).get("reasons", [])
                        ]
                        for case_id in case_ids if case_id in excluded_case_ids
                    },
                    "automation_implemented": any(
                        case_id in implemented_case_ids for case_id in case_ids
                    ),
                    "execution_statuses": {
                        case_id: results.get(case_id, "NOT_EXECUTED") for case_id in case_ids
                    },
                    "evidence_complete": any(case_id in evidence_case_ids for case_id in case_ids),
                    "python_test_mappings": [
                        python_mappings[case_id]
                        for case_id in case_ids if case_id in python_mappings
                    ],
                    "pytest_results": [
                        item for item in execution.get("results", [])
                        if item.get("test_case_id") in case_ids
                    ],
                    "execution_evidence": execution.get("artifacts", {})
                    if set(case_ids) & evidence_case_ids else {},
                }
            )

        total_requirements = len(requirements)
        executed_case_ids = {
            case_id for case_id, status in results.items() if status in {"PASS", "FAIL"}
        }
        passed_case_ids = {case_id for case_id, status in results.items() if status == "PASS"}
        metric_rows = {
            "mapping_coverage": sum(row["mapping_covered"] for row in rows),
            "executable_design_coverage": sum(row["executable_design_covered"] for row in rows),
            "automation_candidate_coverage": sum(row["automation_candidate_covered"] for row in rows),
            "automation_implementation_coverage": sum(row["automation_implemented"] for row in rows),
            "execution_coverage": sum(
                bool(set(row["test_case_ids"]) & executed_case_ids) for row in rows
            ),
            "pass_coverage": sum(bool(set(row["test_case_ids"]) & passed_case_ids) for row in rows),
        }
        metrics = {
            key: self._metric(value, total_requirements)
            for key, value in metric_rows.items()
        }
        metrics["evidence_completeness"] = self._metric(
            len(evidence_case_ids & executed_case_ids),
            len(executed_case_ids),
        )
        if not executed_case_ids:
            metrics["evidence_completeness"]["percent"] = None
            metrics["evidence_completeness"]["status"] = "NOT_APPLICABLE"
        mapped = metrics["mapping_coverage"]["numerator"]
        payload = {
            "run_id": run_id,
            "summary": {
                "requirements": total_requirements,
                "covered_requirements": mapped,
                "uncovered_requirements": total_requirements - mapped,
                "coverage_percent": metrics["mapping_coverage"]["percent"],
                "candidate_test_cases": len(candidate_case_ids),
                "excluded_test_cases": len(excluded_case_ids),
                "metrics": metrics,
            },
            "rows": rows,
        }
        target.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return target

    @staticmethod
    def _metric(numerator: int, denominator: int) -> dict[str, Any]:
        metric: dict[str, Any] = {
            "numerator": numerator,
            "denominator": denominator,
            "percent": round(numerator * 100 / denominator, 1) if denominator else None,
        }
        if denominator == 0:
            metric["status"] = "NOT_APPLICABLE"
        return metric

    @staticmethod
    def _row_status(
        scenario_ids: list[str],
        cases: list[dict[str, Any]],
        results: dict[str, str],
        implemented_case_ids: set[str],
        excluded_case_ids: set[str],
        intake_by_id: dict[str, dict[str, Any]],
    ) -> str:
        if not scenario_ids:
            return "UNMAPPED"
        if not cases:
            return "MAPPED_NO_CASE"
        statuses = [case.get("status") for case in cases]
        if all(status == "Blocked" for status in statuses):
            return "MAPPED_BLOCKED"
        if any(status == "Needs clarification" for status in statuses):
            return "MAPPED_NEEDS_CLARIFICATION"
        linked_ids = {case.get("id") for case in cases}
        linked_results = {results.get(case_id) for case_id in linked_ids}
        if "FAIL" in linked_results:
            return "COVERED_EXECUTED_FAIL"
        if "PASS" in linked_results:
            return "COVERED_EXECUTED_PASS"
        if linked_ids & implemented_case_ids:
            return "COVERED_NOT_EXECUTED"
        linked_exclusions = linked_ids & excluded_case_ids
        if linked_exclusions:
            reason_codes = {
                reason.get("code")
                for case_id in linked_exclusions
                for reason in intake_by_id.get(case_id, {}).get("reasons", [])
            }
            if "A4-EXC-001" in reason_codes or any(
                case.get("clarification") for case in cases
            ):
                return "MAPPED_NEEDS_CLARIFICATION"
            if all(case.get("status") == "Blocked" for case in cases):
                return "MAPPED_BLOCKED"
            return "UNIMPLEMENTED_TEST_CASE"
        if any(case.get("status") == "Blocked" for case in cases):
            return "MAPPED_BLOCKED"
        if any(case.get("status") == "Needs clarification" or case.get("clarification") for case in cases):
            return "MAPPED_NEEDS_CLARIFICATION"
        if any(case.get("automation_candidate") for case in cases):
            return "COVERED_NOT_AUTOMATED"
        return "UNIMPLEMENTED_TEST_CASE"
