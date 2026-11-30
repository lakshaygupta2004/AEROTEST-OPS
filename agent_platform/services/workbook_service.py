from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl import load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from agent_platform.services.artifact_publication import PUBLIC_PREBOOKING_ARTIFACTS
from agent_platform.services.template_workbook import REFERENCE_SHEETS, populate_template
from agent_platform.services.defect_service import DefectService
from agent_platform.services.orchestration_graph import build_orchestration_graph


def mysql_evidence_snapshot(run: dict[str, Any]) -> dict[str, Any] | None:
    """Project only recorded verification facts, independently of browser results.

    The caller may enrich the adapter result with authorized, reviewer and read_at.
    Missing metadata stays unrecorded; created_at is the stored row timestamp,
    not the read timestamp. Persist the sanitized result and register its JSON
    before generating reports, then build the pack before artifact publication.
    """
    evidence = (run.get("execution") or {}).get("mysql_evidence_verification")
    if not isinstance(evidence, dict):
        return None
    record = evidence.get("record")
    record = record if isinstance(record, dict) else {}
    snapshot = {
        key: evidence.get(key, "Not recorded")
        for key in (
            "status", "message", "table", "authorized", "verification_id",
            "read_at", "created_at", "disposition",
        )
    }
    snapshot["reviewer"] = evidence.get("reviewer", record.get("reviewer", "Not recorded"))
    snapshot["record"] = {
        key: record.get(key, "Not recorded")
        for key in (
            "verification_id", "execution_id", "run_id", "dataset", "browser",
            "status", "screenshot_path", "screenshot_sha256", "reviewer",
        )
    }
    snapshot["coverage"] = "Supplemental only; excluded from case and requirement coverage"
    return snapshot


class AgentWorkbookService:
    """Create one Excel workbook with a dedicated worksheet for each agent."""

    def generate(
        self,
        run_id: str,
        root: str | Path,
        run: dict[str, Any],
        rtm: dict[str, Any],
        report: dict[str, Any],
    ) -> Path:
        output_dir = Path(root) / run_id / "reports"
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / "agent-workflow.xlsx"
        temporary = output_dir / "agent-workflow.tmp.xlsx"

        pending_path = Path(root) / run_id / "defects" / "pending.json"
        if pending_path.is_file():
            run = {**run, "pending_defects": json.loads(pending_path.read_text(encoding="utf-8"))}
        workbook = populate_template(run, rtm)
        self._requirements_sheet(workbook, run)
        workbook["Agent 1 Requirements"].title = "Agent 1 Output"
        self._scenarios_sheet(workbook, run)
        workbook["Agent 2 Scenarios"].title = "Agent 2 Output"
        self._test_cases_sheet(workbook, run)
        workbook["Agent 3 Test Cases"].title = "Agent 3 Output"
        self._automation_sheet(workbook, run)
        self._execution_sheet(workbook, run)
        self._public_prebooking_sheet(workbook, run)
        self._mysql_evidence_sheet(workbook, run)
        self._report_sheet(workbook, run, rtm, report)
        self._defect_lifecycle_sheet(workbook, run)
        self._orchestration_sheet(workbook, run)
        evidence_rows = [
            [key, value, (run.get("execution") or {}).get("evidence_classification", "")]
            for key, value in (run.get("execution") or {}).get("artifacts", {}).items()
        ]
        for key in ("extent_report", "report_pack", "mysql_evidence_verification", *PUBLIC_PREBOOKING_ARTIFACTS):
            if (key in (*PUBLIC_PREBOOKING_ARTIFACTS, "mysql_evidence_verification")
                    and any(row[0] == key for row in evidence_rows)):
                continue
            artifact_path = (run.get("artifacts") or {}).get(key)
            registry_entry = (run.get("artifact_registry") or {}).get(key, {})
            if artifact_path:
                evidence_rows.append([
                    key,
                    artifact_path,
                    registry_entry.get(
                        "evidence_classification",
                        (run.get("execution") or {}).get("evidence_classification", ""),
                    ),
                ])
        self._add_sheet(
            workbook, "Evidence Manifest", ["Artifact", "Path", "Classification"], evidence_rows,
        )
        extent_entry = (run.get("artifact_registry") or {}).get("extent_report", {})
        pack_entry = (run.get("artifact_registry") or {}).get("report_pack", {})
        extent_report = report.get("extent_report", {})
        self._add_sheet(
            workbook,
            "Agent 6 Extent",
            ["Field", "Value"],
            [
                ["Status", "AVAILABLE" if extent_entry.get("validated") else "NOT_AVAILABLE"],
                ["Extent report path", extent_entry.get("path", "Not recorded")],
                ["Extent report SHA-256", extent_entry.get("sha256", "Not recorded")],
                ["Validated result count", extent_entry.get("validated_result_count", 0)],
                ["Evidence classification", extent_entry.get("evidence_classification", "Not recorded")],
                ["Report pack path", pack_entry.get("path", "Not recorded")],
                ["Report pack SHA-256", pack_entry.get("sha256", "Recorded in artifact registry")
                 if pack_entry else "Not recorded"],
                ["Execution coverage", (rtm.get("summary") or {}).get("metrics", {}).get(
                    "execution_coverage", {}).get("percent", "Not recorded")],
                ["Pass coverage", (rtm.get("summary") or {}).get("metrics", {}).get(
                    "pass_coverage", {}).get("percent", "Not recorded")],
                ["Source result count", extent_report.get("validated_result_count", 0)],
            ],
        )
        self._add_sheet(
            workbook, "Run Audit", ["Field", "Value"],
            [[key, run.get(key)] for key in ("run_id", "story_id", "mode", "created_at", "status")],
        )

        try:
            workbook.save(temporary)
            self._validate_template_output(temporary, run)
            temporary.replace(target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        return target

    @classmethod
    def _mysql_evidence_sheet(cls, workbook: Workbook, run: dict[str, Any]) -> None:
        evidence = mysql_evidence_snapshot(run)
        if evidence is None:
            return
        rows = [
            ["Verification", label, evidence[key]]
            for key, label in (
                ("status", "Status"), ("message", "Message"), ("table", "Table"),
                ("authorized", "Explicit authorization"), ("reviewer", "Reviewer"),
                ("verification_id", "Verification ID"), ("read_at", "Read timestamp"),
                ("created_at", "Stored row timestamp"), ("disposition", "Disposition"),
                ("coverage", "Coverage"),
            )
        ]
        rows.extend(["Actual record", key, value] for key, value in evidence["record"].items())
        artifact = (run.get("artifacts") or {}).get("mysql_evidence_verification")
        if artifact:
            rows.append(["Artifact", "mysql_evidence_verification", artifact])
        cls._add_sheet(
            workbook, "MySQL Evidence Verification", ["Category", "Field", "Value"], rows,
        )

    @classmethod
    def _public_prebooking_sheet(cls, workbook: Workbook, run: dict[str, Any]) -> None:
        execution = run.get("execution") or {}
        evidence = execution.get("public_prebooking")
        if not isinstance(evidence, dict) or not evidence:
            return
        rows = [
            ["Summary", "Status", evidence.get("status", "Not recorded"), ""],
            ["Authorization", "Reviewer", evidence.get("reviewer", "Not recorded"), ""],
            ["Authorization", "Scope", evidence.get("scope", "Not recorded"), ""],
            ["Summary", "Classification", execution.get("evidence_classification", "Not recorded"), ""],
            ["Summary", "Coverage", "Supplemental only; excluded from case and requirement coverage", ""],
        ]
        for name in (
            "credentials_entered", "passenger_details_entered", "authentication_submitted",
            "booking_submitted", "payment_submitted",
        ):
            rows.append(["Safety", name, evidence.get(name, "Not recorded"), "Expected: False"])
        for name, check in (evidence.get("checks") or {}).items():
            rows.append([
                "Check", name, check.get("status", "Not recorded"),
                {key: value for key, value in check.items() if key != "status"},
            ])
        for filename, checksum in (evidence.get("screenshots") or {}).items():
            rows.append(["Screenshot", filename, checksum, "SHA-256"])
        artifacts = {**(execution.get("artifacts") or {}), **(run.get("artifacts") or {})}
        for key in PUBLIC_PREBOOKING_ARTIFACTS:
            if artifacts.get(key):
                rows.append(["Artifact", key, artifacts[key], ""])
        cls._add_sheet(
            workbook, "Authorized Public Prebooking",
            ["Category", "Check or Field", "Status or Value", "Details"], rows,
        )

    @staticmethod
    def _validate_template_output(path: Path, run: dict[str, Any]) -> None:
        workbook = load_workbook(path)
        try:
            if workbook.sheetnames[:6] != REFERENCE_SHEETS:
                raise ValueError("Workbook does not preserve the template sheet order")
            sheet = workbook["TEST CASES"]
            count = 0
            expected_step = 0
            for row in sheet.iter_rows(min_row=2, values_only=True):
                if row[1]:
                    count += 1
                    expected_step = 1
                else:
                    expected_step += 1
                    if any(row[:4]):
                        raise ValueError("Continuation row contains case metadata")
                if not row[4] or not str(row[4]).startswith(f"{expected_step}. ") or not row[5]:
                    raise ValueError("Invalid numbered test step or expected result")
            if count != len(run.get("cases", [])):
                raise ValueError("Workbook test-case count does not match the run")
        finally:
            workbook.close()

    def generate_rtm_xlsx(
        self,
        run_id: str,
        root: str | Path,
        run: dict[str, Any],
        rtm: dict[str, Any],
    ) -> Path:
        output_dir = Path(root) / run_id / "reports"
        output_dir.mkdir(parents=True, exist_ok=True)
        target = output_dir / "rtm.xlsx"
        temporary = output_dir / "rtm.tmp.xlsx"
        workbook = Workbook()
        workbook.remove(workbook.active)
        summary = rtm.get("summary", {})
        metrics = summary.get("metrics", {})
        metric_rows = [
            [
                label,
                "N/A" if metrics.get(key, {}).get("status") == "NOT_APPLICABLE"
                else metrics.get(key, {}).get("percent", 0),
                metrics.get(key, {}).get("numerator", 0),
                metrics.get(key, {}).get("denominator", 0),
            ]
            for label, key in (
                ("Requirement-to-case mapping coverage", "mapping_coverage"),
                ("Executable design coverage", "executable_design_coverage"),
                ("Requirements covered by candidate cases", "automation_candidate_coverage"),
                ("Automation implementation coverage", "automation_implementation_coverage"),
                ("Execution coverage", "execution_coverage"),
                ("Pass coverage", "pass_coverage"),
                ("Evidence completeness", "evidence_completeness"),
            )
        ]
        metric_rows.extend([
            ["Unique candidate test cases", "", summary.get("candidate_test_cases", 0), ""],
            ["Excluded test cases", "", summary.get("excluded_test_cases", 0), ""],
        ])
        self._add_sheet(
            workbook,
            "Summary",
            ["Coverage Metric", "Percent", "Numerator", "Denominator"],
            [
                ["Run ID", run_id, "", ""],
                ["Story ID", run.get("story_id"), "", ""],
                *metric_rows,
                ["Requirements", summary.get("requirements", 0), "", ""],
            ],
        )
        self._add_sheet(
            workbook,
            "Requirement RTM",
            [
                "Requirement ID",
                "Type",
                "Requirement",
                "Scenario IDs",
                "Test Case IDs",
                "Coverage Status",
                "Mapping Covered",
                "Executable Design Covered",
                "Automation Candidate",
                "Automation Implemented",
                "Evidence Complete",
                "Python Test Mapping",
                "Pytest Result",
                "Execution Evidence",
            ],
            [
                [
                    item.get("requirement_id"),
                    item.get("requirement_type"),
                    item.get("description"),
                    item.get("scenario_ids", []),
                    item.get("test_case_ids", []),
                    item.get("coverage_status"),
                    item.get("mapping_covered"),
                    item.get("executable_design_covered"),
                    item.get("automation_candidate_covered"),
                    item.get("automation_implemented"),
                    item.get("evidence_complete"),
                    item.get("python_test_mappings", []),
                    item.get("pytest_results", []),
                    item.get("execution_evidence", {}),
                ]
                for item in rtm.get("rows", [])
            ],
        )
        try:
            workbook.save(temporary)
            temporary.replace(target)
        except Exception:
            temporary.unlink(missing_ok=True)
            raise
        return target

    @classmethod
    def _add_sheet(
        cls,
        workbook: Workbook,
        title: str,
        headers: list[str],
        rows: list[list[Any]],
    ) -> None:
        sheet = workbook.create_sheet(title=title)
        sheet.append(headers)
        for row in rows:
            sheet.append([cls._cell_value(value) for value in row])

        sheet.freeze_panes = "A2"
        sheet.sheet_view.showGridLines = False
        sheet.auto_filter.ref = sheet.dimensions
        header_fill = PatternFill(fill_type="solid", fgColor="263831")
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
            cell.alignment = Alignment(vertical="center", wrap_text=True)
        sheet.row_dimensions[1].height = 30

        for column_cells in sheet.columns:
            max_length = max(
                (
                    len(lines[0])
                    for cell in column_cells
                    if (lines := str(cell.value or "").splitlines())
                ),
                default=10,
            )
            column_index = column_cells[0].column
            sheet.column_dimensions[get_column_letter(column_index)].width = min(
                max(max_length + 2, 14),
                48,
            )
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)

    @staticmethod
    def _cell_value(value: Any) -> Any:
        if value is None:
            return ""
        if isinstance(value, dict):
            value = "\n".join(f"{key}: {cls_value}" for key, item in value.items()
                              if (cls_value := AgentWorkbookService._cell_value(item)) != "")
        elif isinstance(value, (list, tuple)):
            value = ", ".join(str(AgentWorkbookService._cell_value(item)) for item in value)
        if isinstance(value, str) and value.startswith(("=", "+", "-", "@")):
            return f"'{value}"
        return value

    @staticmethod
    def _requirements_sheet(workbook: Workbook, run: dict[str, Any]) -> None:
        rows = [
            [
                item.get("id"),
                item.get("requirement_type"),
                item.get("classification"),
                item.get("status"),
                item.get("source"),
                item.get("description"),
                item.get("clarification"),
                item.get("source_lineage", []),
                item.get("legacy_id_mapping", []),
            ]
            for item in run.get("requirements", [])
        ]
        rows.extend(
            ["WARNING", "", "", "Review", "Agent 1", warning, "", "", ""]
            for warning in run.get("requirement_clarifications", [])
        )
        for item in run.get("technical_requirements", []):
            rows.append(
                [
                    item.get("id"),
                    item.get("classification"),
                    item.get("classification"),
                    "Review",
                    item.get("source"),
                    item.get("text"),
                    "",
                    item.get("source_lineage", []),
                    item.get("legacy_id_mapping", []),
                ]
            )
        for item in run.get("ambiguities", []):
            rows.append(
                [
                    item.get("id"),
                    "AMBIGUITY",
                    item.get("classification"),
                    "Needs clarification",
                    item.get("source"),
                    item.get("text"),
                    item.get("text"),
                    item.get("source_lineage", []),
                    [],
                ]
            )
        for item in run.get("source_metadata", []):
            rows.append(
                [
                    item.get("id"),
                    "METADATA",
                    item.get("classification"),
                    "Informational",
                    item.get("source"),
                    item.get("text"),
                    "",
                    item.get("source_lineage", []),
                    item.get("legacy_id_mapping", []),
                ]
            )
        AgentWorkbookService._add_sheet(
            workbook,
            "Agent 1 Requirements",
            [
                "Requirement ID",
                "Type",
                "Classification",
                "Status",
                "Source",
                "Requirement or Analysis Note",
                "Clarification",
                "Source Lineage",
                "Legacy ID Mapping",
            ],
            rows,
        )
    @staticmethod
    def _scenarios_sheet(workbook: Workbook, run: dict[str, Any]) -> None:
        rows = [
            [
                item.get("id"),
                item.get("kind"),
                item.get("status"),
                item.get("name"),
                item.get("description"),
                item.get("requirement_ids", []),
                item.get("acceptance_criteria_ids", []),
                item.get("business_rule_ids", []),
                item.get("priority"),
                item.get("rationale"),
                item.get("preconditions", []),
                item.get("expected_behavior"),
                item.get("automation_candidate"),
                item.get("clarification"),
            ]
            for item in run.get("scenarios", [])
        ]
        AgentWorkbookService._add_sheet(
            workbook,
            "Agent 2 Scenarios",
            [
                "Scenario ID",
                "Kind",
                "Status",
                "Name",
                "Description",
                "Requirement IDs",
                "Acceptance Criteria IDs",
                "Business Rule IDs",
                "Priority",
                "Rationale",
                "Preconditions",
                "Expected Behavior",
                "Automation Candidate",
                "Clarification",
            ],
            rows,
        )

    @staticmethod
    def _test_cases_sheet(workbook: Workbook, run: dict[str, Any]) -> None:
        rows = []
        for item in run.get("cases", []):
            steps = item.get("steps") or []
            strategy = item.get("test_data_strategy") or {}
            fields = list(strategy.get("fields") or [])
            fields.extend(
                {"name": name, "value": value}
                for name, value in (item.get("test_data") or {}).items()
            )
            fields.extend(
                {"name": label, "value": strategy[key]}
                for key, label in (
                    ("generation_rule", "Generation rule"),
                    ("constraints", "Constraints"),
                    ("prohibited_hardcoding", "Prohibited hardcoding"),
                    ("validation_notes", "Validation notes"),
                )
                if strategy.get(key)
            )
            remarks = []
            for label, value in (
                ("Remarks", item.get("remarks")),
                ("Clarification", item.get("clarification")),
                ("Expected result", item.get("expected_result")),
                ("Requirements", item.get("requirement_ids")),
                ("Acceptance criteria", item.get("acceptance_criteria_ids")),
                ("Business rules", item.get("business_rule_ids")),
            ):
                if value:
                    remarks.append(f"{label}: {AgentWorkbookService._cell_value(value)}")
            for index in range(max(len(steps), len(fields), 1)):
                step = steps[index] if index < len(steps) else {}
                field = fields[index] if index < len(fields) else {}
                metadata = [
                    run.get("story_id"), "", item.get("scenario_id"), item.get("id"), "",
                    item.get("title"), item.get("objective"), item.get("category"),
                    item.get("priority"), item.get("status"), item.get("automation_classification"),
                    item.get("automation_candidate"), item.get("prerequisites", []),
                    strategy.get("dataset_key"), strategy.get("source"), "",
                    item.get("testing_type") or item.get("category") or "Functional",
                ] if index == 0 else [""] * 18
                field_details = []
                if field.get("source"):
                    field_details.append(str(field["source"]))
                if field.get("value") is not None:
                    field_details.append(str(AgentWorkbookService._cell_value(field["value"])))
                if field.get("rule"):
                    field_details.append(str(field["rule"]))
                if field.get("runtime_variable"):
                    field_details.append(str(field["runtime_variable"]))
                rows.append([
                    *metadata,
                    step.get("step_number") if step else "", step.get("action", ""),
                    step.get("expected_observation", ""),
                    field.get("name", ""), " | ".join(field_details),
                    "", "", "", "",
                    "\n".join(remarks) if index == 0 else "", item.get("id") if index == 0 else "",
                    (
                        item.get("priority_reason")
                        or item.get("priority_rationale")
                    ) if index == 0 else "",
                    item.get("priority_source") if index == 0 else "",
                    item.get("primary_testing_type")
                    or item.get("testing_type")
                    or item.get("category") if index == 0 else "",
                    item.get("secondary_testing_types", []) if index == 0 else "",
                ])
        AgentWorkbookService._add_sheet(
            workbook,
            "Agent 3 Test Cases",
            [
                "Story Key",
                "Module",
                "Test Scenario ID",
                "Test Case ID",
                "Legacy Test Case ID",
                "Test Case Title",
                "Objective",
                "Category",
                "Priority",
                "Status",
                "Automation Classification",
                "Automation Candidate",
                "Prerequisites",
                "Dataset Key",
                "Test Data Source",
                "Test Scope",
                "Testing Type",
                "Step No.",
                "Steps to Execute",
                "Expected Observation / Result",
                "Test Data Field",
                "Test Data Value / Rule",
                "Actual Result",
                "Pass/Fail",
                "Defect ID",
                "Evidence Path",
                "Remarks",
                "Artifact ID",
                "Priority Reason",
                "Priority Source",
                "Primary Testing Type",
                "Secondary Testing Types",
            ],
            rows,
        )
        sheet = workbook["Agent 3 Test Cases"]
        validation = DataValidation(
            type="list",
            formula1='"Pass,Fail,Blocked,Not Executed,Skipped No Inventory"',
            allow_blank=True,
        )
        validation.error = "Select an execution status from the list."
        validation.showErrorMessage = True
        sheet.add_data_validation(validation)
        validation.add(f"V2:V{max(sheet.max_row, 2)}")
        for value, color in (
            ("Pass", "C6EFCE"), ("Fail", "FFC7CE"), ("Blocked", "FCE4D6"),
            ("Not Executed", "E7E6E6"), ("Skipped No Inventory", "DDEBF7"),
        ):
            sheet.conditional_formatting.add(
                f"V2:V{max(sheet.max_row, 2)}",
                CellIsRule(operator="equal", formula=[f'"{value}"'],
                           fill=PatternFill(fill_type="solid", fgColor=color)),
            )

    @staticmethod
    def _automation_sheet(workbook: Workbook, run: dict[str, Any]) -> None:
        automation = run.get("automation") or {}
        rows = []
        intake_by_id = {
            entry["test_case_id"]: entry for entry in automation.get("intake", {}).get("cases", [])
        }
        for index, case in enumerate(run.get("cases", []), start=1):
            assessment = intake_by_id.get(case.get("id"), {})
            mapping = next(
                (item for item in automation.get("python_test_mappings", [])
                 if item.get("test_case_id") == case.get("id")),
                {},
            )
            reasons = assessment.get("reasons", [])
            is_live = automation.get("locator_verification_mode") == "VERIFIED_LIVE"
            rows.append([
                index, run.get("run_id"), run.get("story_id"), case.get("id"),
                case.get("automation_candidate"), assessment.get("status", "NOT_ASSESSED_PREVIEW_ONLY"),
                "; ".join(f"{item['code']}: {item['reason']}" for item in reasons)
                if reasons else (
                    "Validated live locator policy evidence."
                    if is_live else "Validated replay fixture; not live locator evidence."
                ),
                automation.get("locator_verification_mode", ""), mapping.get("scenario_id", ""), mapping.get("dataset_key", ""),
                mapping.get("pytest_node_id", ""), mapping.get("page_object", ""),
                "Generated Python", mapping.get("test_file", ""),
                "Replay fixture test mapped to Agent 3", automation.get("package_id", ""),
                automation.get("source_manifest_sha256", ""),
                automation.get("quality_gate_status", "NOT_ASSESSED"),
                automation.get("critical_findings", 0), automation.get("major_findings", 0),
                automation.get("auto_approval_status", "NOT_EVALUATED"),
                "Deterministic replay policy", "1.0", "No",
                automation.get("plan_zip", ""), automation.get("executable_zip", ""),
                automation.get("locator_registry_sha256", ""), run.get("created_at"),
                case.get("priority"),
                case.get("priority_reason") or case.get("priority_rationale"),
            ])
        AgentWorkbookService._add_sheet(
            workbook,
            "Agent 4 Automation",
            [
                "Serial No.", "Run ID", "Story Key", "Test Case ID",
                "Automation Candidate", "Automation Status", "Eligibility Reason",
                "Locator Verification Mode", "Scenario ID", "Dataset Key",
                "Pytest Node ID", "Page Object Method", "File Action", "Python Test File",
                "Change Summary", "Package ID", "Source Manifest SHA-256", "Quality Gate",
                "Critical Findings", "Major Findings", "Autonomous Decision", "Policy",
                "Policy Version", "Live Package Applied", "Plan ZIP Path",
                "Executable ZIP Path", "Artifact / Diff Path", "Last Updated",
                "Priority", "Priority Reason",
            ],
            rows,
        )

    @staticmethod
    def _execution_sheet(workbook: Workbook, run: dict[str, Any]) -> None:
        execution = run.get("execution") or {}
        rows = [
            ["Story ID", run.get("story_id")],
            ["Mode", run.get("mode", "replay")],
            ["Browser", execution.get("browser", "")],
            ["Execution Mode", execution.get("execution_mode", "NOT_STARTED")],
            ["Pytest Node IDs", execution.get("pytest_node_ids", [])],
            ["Exit Code", execution.get("exit_code", "")],
            ["Defect Assessment", execution.get("defect_assessment", "Not assessed.")],
            [
                "Defect Count",
                len(execution.get("defects", []))
                if execution.get("status") not in {"NOT_EXECUTED", "NOT_ELIGIBLE"}
                else "Not assessed",
            ],
            ["Log Path", execution.get("log_path", "")],
            ["Execution Status", execution.get("status", "Not started")],
            ["Live Site Called", "Yes" if execution.get("live_execution") is True else "No"],
            ["Test Execution Results", "Design statuses are not execution results."],
        ]
        if execution.get("results"):
            rows.extend(
                [
                    item.get("test_case_id"),
                    item.get("status"),
                    f"{item.get('failure_classification', '')} | pytest node: {item.get('pytest_node_id', '')} | exit: {item.get('exit_code', '')}",
                ]
                for item in execution["results"]
            )
        else:
            rows.append(["Execution", execution.get("status", "NOT_EXECUTED"),
                         "No browser scripts were run."])
        if execution.get("artifacts"):
            evidence_label = (
                "Live execution evidence"
                if execution.get("live_execution") is True
                else "Replay evidence artifact"
            )
            rows.extend(
                [[label, execution["artifacts"].get(key, ""), evidence_label]
                 for label, key in (
                     ("Pytest HTML", "pytest_html"),
                     ("JUnit XML", "junit_xml"),
                     ("Automation Log", "automation_log"),
                     ("Console Output", "console_output"),
                     ("Execution Summary", "execution_summary"),
                     ("Evidence Manifest", "evidence_manifest"),
                     ("Browser Screenshot", "browser_screenshot"),
                     ("Browser Metadata", "live_browser_metadata"),
                 )]
            )
        pending = run.get("pending_defects") or []
        rows.append(["Human Intervention Required", str(len(pending))])
        rows.append(["Pending Defect IDs", ", ".join(str(item.get("defect_id") or item.get("id") or "") for item in pending)])
        rows.append(["Defect Approval Statuses", ", ".join(str(item.get("approval_status") or "pending") for item in pending)])
        rows.extend(
            [
                ["Defect ID", "Test Case ID", "Summary"],
                *[
                    [defect.get("id"), defect.get("test_case_id"), defect.get("summary")]
                    for defect in execution.get("defects", [])
                ],
            ]
        )
        AgentWorkbookService._add_sheet(
            workbook,
            "Agent 5 Execution",
            ["Field or Test Case ID", "Result or Mode", "Notes"],
            rows,
        )

    @staticmethod
    def _report_sheet(
        workbook: Workbook,
        run: dict[str, Any],
        rtm: dict[str, Any],
        report: dict[str, Any],
    ) -> None:
        priority_counts = {
            priority: sum(
                str(case.get("priority") or "").strip().upper() == priority
                for case in run.get("cases", [])
            )
            for priority in ("P1", "P2", "P3")
        }
        unassigned_priority_count = sum(
            str(case.get("priority") or "").strip().upper() not in {"P1", "P2", "P3"}
            for case in run.get("cases", [])
        )
        rows: list[list[Any]] = [
            ["Run ID", run.get("run_id")],
            ["Story ID", run.get("story_id")],
            ["Story Summary", run.get("requirement_summary")],
            ["Created At", run.get("created_at")],
            ["Run Status", run.get("status")],
            ["Analysis Model", run.get("analysis_model")],
            ["Execution Status", (run.get("execution") or {}).get("status")],
            ["Requirement Count", report.get("summary", {}).get("requirement_count", 0)],
            ["Scenario Count", report.get("summary", {}).get("scenario_count", 0)],
            ["Test Case Count", report.get("summary", {}).get("test_case_count", 0)],
            ["P1 Test Cases", priority_counts["P1"]],
            ["P2 Test Cases", priority_counts["P2"]],
            ["P3 Test Cases", priority_counts["P3"]],
            ["Unassigned / Unsupported Priority", unassigned_priority_count],
            ["Artifact Schema Version", run.get("artifact_schema_version", "legacy")],
            ["Agent Policy Version", run.get("agent_policy_version", "legacy")],
            ["Safety Boundary", report.get("safety_boundary", "")],
            ["RTM", "Mapping, executable, automation, execution, pass, and evidence coverage are separate."],
            [],
        ]
        rows.extend(
            [label, metric.get("percent", 0), f"{metric.get('numerator', 0)}/{metric.get('denominator', 0)}"]
            for label, metric in rtm.get("summary", {}).get("metrics", {}).items()
        )
        rows.append(
            [
                "Requirement ID",
                "Requirement Type",
                "Description",
                "Scenario IDs",
                "Test Case IDs",
                "Coverage Status",
            ]
        )
        rows.append([])
        rows.extend(
            [
                item.get("requirement_id"),
                item.get("requirement_type"),
                item.get("description"),
                item.get("scenario_ids", []),
                item.get("test_case_ids", []),
                item.get("coverage_status"),
            ]
            for item in rtm.get("rows", [])
        )
        AgentWorkbookService._add_sheet(
            workbook,
            "Agent 6 Report",
            ["Run Summary", "Value", "Description", "Scenario IDs", "Test Case IDs", "Coverage Status"],
            rows,
        )

    @staticmethod
    def _defect_lifecycle_sheet(workbook: Workbook, run: dict[str, Any]) -> None:
        defects = [
            *(run.get("pending_defects") or []),
            *((run.get("execution") or {}).get("defects") or []),
        ]
        unique: dict[str, dict[str, Any]] = {}
        for defect in defects:
            if not isinstance(defect, dict):
                continue
            defect_id = str(defect.get("defect_id") or defect.get("id") or "")
            if defect_id:
                unique.setdefault(defect_id, defect)
        rows = []
        for defect in unique.values():
            approval_status = str(defect.get("approval_status") or "pending").upper()
            original_failure = defect.get("original_failure") or {}
            rerun_history = defect.get("rerun_history") or []
            latest_rerun = rerun_history[-1] if rerun_history else {}
            rows.append([
                defect.get("defect_id") or defect.get("id"),
                defect.get("run_id") or run.get("run_id"),
                defect.get("story_id") or run.get("story_id"),
                defect.get("stage") or defect.get("source"),
                defect.get("evidence_classification") or DefectService.evidence_classification(run),
                defect.get("test_case_id"),
                defect.get("summary"),
                defect.get("description"),
                defect.get("category") or "Unclassified",
                defect.get("severity") or "Unclassified",
                defect.get("priority"),
                defect.get("status") or "PENDING_REVIEW",
                defect.get("jira_action_recommendation")
                or DefectService.jira_action_recommendation(
                    str(defect.get("status") or "PENDING_REVIEW"),
                ),
                approval_status,
                "YES" if approval_status == "APPROVED" else "NO",
                defect.get("jira_issue_key"),
                defect.get("evidence"),
                original_failure.get("summary"),
                original_failure.get("description"),
                latest_rerun.get("run_id"),
                latest_rerun.get("timestamp"),
                latest_rerun.get("mode"),
                latest_rerun.get("result") or defect.get("rerun_outcome"),
                latest_rerun.get("error"),
                defect.get("review_history") or defect.get("approval_history"),
                (defect.get("jira_status_snapshot") or {}).get("status"),
                (defect.get("jira_status_snapshot") or {}).get("resolution"),
                (defect.get("jira_status_snapshot") or {}).get("observed_at"),
                defect.get("jira_status_read_state") or "NOT_REQUESTED",
                defect.get("jira_status_read_error"),
                latest_rerun.get("test_case_id"),
                latest_rerun.get("manifest_path"),
                latest_rerun.get("manifest_sha256"),
                latest_rerun.get("reviewer"),
                latest_rerun.get("note"),
            ])
        AgentWorkbookService._add_sheet(
            workbook,
            "Defect Lifecycle",
            [
                "Defect ID", "Run ID", "Story ID", "Agent / Stage",
                "Evidence Classification", "Test Case ID", "Summary", "Description", "Type / Category",
                "Severity", "Priority", "Lifecycle State", "Recommended Jira Action",
                "Approval Decision", "Approved Flag", "Jira Issue",
                "Evidence References", "Original Failure Summary",
                "Original Failure Description", "Latest Rerun ID", "Rerun Timestamp",
                "Rerun Mode", "Rerun Outcome", "Rerun Error", "Review History",
                "Jira Observed Status", "Jira Observed Resolution", "Jira Status Observed At",
                "Jira Status Read State", "Jira Status Read Error", "Rerun Test Case ID",
                "Rerun Evidence Manifest", "Rerun Manifest SHA-256", "Rerun Reviewer", "Rerun Review Note",
            ],
            rows,
        )

    @staticmethod
    def _orchestration_sheet(workbook: Workbook, run: dict[str, Any]) -> None:
        graph = build_orchestration_graph(run)
        rows = [
            [
                node["order"],
                node["agent"],
                node["label"],
                node["status"],
                node["evidence_classification"],
                node["depends_on"],
                node["detail"],
                ", ".join(node["outputs"]),
            ]
            for node in graph["nodes"]
        ]
        rows.extend(
            ["", "HANDOFF", edge["from"], "→", "", edge["to"], edge["label"], ""]
            for edge in graph["edges"]
        )
        AgentWorkbookService._add_sheet(
            workbook,
            "Orchestration Graph",
            [
                "Order", "Agent", "Stage", "Status", "Evidence Classification",
                "Depends On", "Observed State", "Available Outputs",
            ],
            rows,
        )
