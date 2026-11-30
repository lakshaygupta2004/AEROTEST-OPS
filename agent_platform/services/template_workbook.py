from __future__ import annotations

from copy import copy
import hashlib
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import CellIsRule
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation


TEMPLATE = (
    Path(__file__).resolve().parents[2] / "documentation" / "original-workbook"
    / "IRCTC_Air_Full_Project_Test_Documentation.xlsx"
)
REFERENCE_SHEETS = [
    "Index", "Test Requirements", "TEST SCENARIO", "TEST CASES", "DEFECT REPORT", "RTM",
]
TEMPLATE_SHA256 = "2d27580c82a92a8c362426765ccd882a444a6ddcc9ff651313c41eaba4b4fed3"


def _readable(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, dict):
        return "; ".join(f"{key}: {_readable(item)}" for key, item in value.items())
    if isinstance(value, (list, tuple)):
        return ", ".join(_readable(item) for item in value)
    text = str(value)
    return "'" + text if text.startswith(("=", "+", "-", "@")) else text


def _replace_rows(sheet: Any, rows: list[list[Any]]) -> None:
    patterns = [[copy(sheet.cell(row, col)._style) for col in range(1, sheet.max_column + 1)]
                for row in (2, 3)]
    if sheet.max_row > 1:
        sheet.delete_rows(2, sheet.max_row - 1)
    for row_index, values in enumerate(rows, 2):
        for col, value in enumerate(values, 1):
            cell = sheet.cell(row_index, col)
            cell._style = copy(patterns[(row_index - 2) % 2][col - 1])
            cell.value = _readable(value) if value is not None else None
    for table in sheet.tables.values():
        table.ref = f"A1:{sheet.cell(1, sheet.max_column).column_letter}{max(2, len(rows) + 1)}"
        if table.autoFilter:
            table.autoFilter.ref = table.ref


def _public_template() -> Workbook:
    """Generate an empty application-owned layout without private sample data."""
    headers = {
        "Index": ["Section", "Description", "Run details"],
        "Test Requirements": ["Story ID", "Requirement ID", "Description", "Acceptance criterion", "Business rule"],
        "TEST SCENARIO": ["Story ID", "Scenario ID", "Name", "Description", "Requirement IDs"],
        "TEST CASES": ["Scenario ID", "Test case ID", "Title", "Prerequisites", "Step", "Expected observation", "Actual observation", "Status", "Defect ID", "Remarks"],
        "DEFECT REPORT": ["Number", "Defect ID", "Summary", "Reproducible", "Steps", "Severity", "Priority", "Reporter", "Date", "Status", "Remarks"],
        "RTM": ["Number", "Requirement ID", "Description", "Scenario IDs", "Test case IDs", "Remarks"],
    }
    workbook = Workbook()
    workbook.remove(workbook.active)
    workbook.properties.description = "Generated public layout; private reference workbook not supplied."
    for name in REFERENCE_SHEETS:
        sheet = workbook.create_sheet(name)
        sheet.append(headers[name])
        sheet.freeze_panes = "A2"
        sheet.sheet_view.showGridLines = False
        for cell in sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(fill_type="solid", fgColor="23415A")
            sheet.column_dimensions[cell.column_letter].width = 26
        for row in (2, 3):
            sheet.row_dimensions[row].height = 30
            for column in range(1, len(headers[name]) + 1):
                sheet.cell(row, column).alignment = Alignment(vertical="top", wrap_text=True)
    workbook["TEST CASES"].add_data_validation(DataValidation(type="list", formula1='"Pass,Fail"'))
    for value, color in (("Pass", "E2F0D9"), ("Fail", "FCE4D6")):
        workbook["TEST CASES"].conditional_formatting.add(
            "H2:H3", CellIsRule(operator="equal", formula=[f'"{value}"'],
                                fill=PatternFill(fill_type="solid", fgColor=color)),
        )
    return workbook


def populate_template(run: dict[str, Any], rtm: dict[str, Any]) -> Any:
    try:
        if hashlib.sha256(TEMPLATE.read_bytes()).hexdigest() != TEMPLATE_SHA256:
            raise ValueError("Reference workbook checksum differs from the inspected sample")
        workbook = load_workbook(TEMPLATE)
    except FileNotFoundError:
        workbook = _public_template()
    except (OSError, ValueError, KeyError) as error:
        raise RuntimeError(f"TEMPLATE_WORKBOOK_UNAVAILABLE: {TEMPLATE}") from error
    if workbook.sheetnames != REFERENCE_SHEETS:
        raise ValueError("TEMPLATE_WORKBOOK_UNAVAILABLE: unexpected reference sheets")

    requirements = run.get("requirements", [])
    index = workbook["Index"]
    index["B2"] = f"AEROTEST OPS: {_readable(run.get('run_id'))}"
    index["B3"] = f"Story: {_readable(run.get('story_id'))}; mode: {_readable(run.get('mode'))}"
    index["C6"] = f"{len(requirements)} run requirements and business rules."
    index["C7"] = f"{len(run.get('scenarios', []))} run scenarios."
    index["C8"] = f"{len(run.get('cases', []))} run test cases, one step per row."
    index["C9"] = "Defects recorded for this run."
    index["C10"] = "Run requirement-to-scenario and test-case mappings."
    index["C16"] = "Run requirement, scenario and test case identifiers match the RTM."
    index["C17"] = "Test data and Python automation mappings come from this run."
    _replace_rows(workbook["Test Requirements"], [
        [run.get("story_id"), item.get("id"), item.get("description"),
         item.get("description") if item.get("requirement_type") == "AC" else "",
         item.get("description") if item.get("requirement_type") == "BR" else ""]
        for item in requirements
    ])
    _replace_rows(workbook["TEST SCENARIO"], [
        [run.get("story_id"), item.get("id"), item.get("name"),
         item.get("description"), item.get("requirement_ids")]
        for item in run.get("scenarios", [])
    ])
    defects = (run.get("execution") or {}).get("defects") or []
    pending_defects = run.get("pending_defects") or []
    defect_rows = []
    seen_defects: set[str] = set()
    all_defects = [*pending_defects, *defects]
    for defect in all_defects:
        defect_id = str(defect.get("defect_id") or defect.get("id") or "")
        if defect_id and defect_id in seen_defects:
            continue
        if defect_id:
            seen_defects.add(defect_id)
        remarks = defect.get("remarks") or ""
        approval_status = str(defect.get("approval_status") or "pending").lower()
        lifecycle_status = defect.get("status") or (
            {
                "approved": "OPEN",
                "rejected": "REJECTED",
                "ignored": "IGNORED",
            }.get(approval_status, "PENDING_REVIEW")
        )
        if str(lifecycle_status).upper() == "OPEN":
            lifecycle_status = "ACCEPTED"
        audit_details = [
            f"Type: {defect.get('category', 'Unclassified')}",
            f"Evidence: {defect.get('evidence_classification', 'NOT_RECORDED')}",
            f"Lifecycle: {lifecycle_status}",
            f"Recommended Jira action: {defect.get('jira_action_recommendation', '')}",
            f"Approval: {'APPROVED' if approval_status == 'approved' else approval_status.upper()}",
            f"Approved Flag: {'YES' if approval_status == 'approved' else 'NO'}",
            (
                f"Human intervention completed: {approval_status}"
                if approval_status in {"approved", "rejected", "ignored"}
                else "Human review required: pending approval"
            ),
        ]
        if defect.get("jira_issue_key"):
            audit_details.append(f"Jira: {defect['jira_issue_key']}")
        if defect.get("jira_status_snapshot"):
            observed = defect["jira_status_snapshot"]
            audit_details.append(f"Jira observed status: {observed.get('status')} ({defect.get('jira_status_read_state')}); observed {observed.get('observed_at')}")
        if defect.get("jira_status_read_error"):
            audit_details.append(f"Jira status read error: {defect['jira_status_read_error']}")
        if defect.get("rerun_outcome"):
            audit_details.append(f"Rerun: {defect['rerun_outcome']}")
        if defect.get("rerun_history"):
            latest = defect["rerun_history"][-1]
            audit_details.append(f"Retest evidence: {latest.get('run_id')} / {latest.get('mode')} / {latest.get('test_case_id')}")
        remarks = "; ".join([*audit_details, str(remarks)]).strip("; ")
        defect_rows.append([
            len(defect_rows) + 1, defect_id, defect.get("summary"),
            defect.get("reproducible"), defect.get("steps_to_reproduce"), defect.get("severity"),
            defect.get("priority"), defect.get("reported_by") or defect.get("reviewer"),
            defect.get("reported_date") or defect.get("approved_at") or defect.get("created_at"),
            str(lifecycle_status).upper(), remarks,
        ])
    _replace_rows(workbook["DEFECT REPORT"], defect_rows)

    sheet = workbook["TEST CASES"]
    first_styles = [copy(sheet.cell(2, col)._style) for col in range(1, 11)]
    next_styles = [copy(sheet.cell(3, col)._style) for col in range(1, 11)]
    first_height = sheet.row_dimensions[2].height
    next_height = sheet.row_dimensions[3].height
    if sheet.max_row > 1:
        sheet.delete_rows(2, sheet.max_row - 1)
    mappings = {x.get("test_case_id"): x for x in (run.get("automation") or {}).get("python_test_mappings", [])}
    results = {x.get("test_case_id"): x for x in (run.get("execution") or {}).get("results", [])}
    for case in run.get("cases", []):
        steps = case.get("steps") or []
        if not steps:
            raise ValueError(f"Test case {case.get('id')} has no steps")
        mapping = mappings.get(case.get("id"), {})
        result = results.get(case.get("id"), {})
        remarks = (
            f"Test Data: {_readable(case.get('test_data_strategy', {}))}; "
            f"{_readable(case.get('test_data', {}))}\n"
            f"Priority: {_readable(case.get('priority'))}\n"
            f"Automation: {_readable(mapping.get('pytest_node_id'))}"
        )
        for index, step in enumerate(steps, 1):
            action, expected = step.get("action"), step.get("expected_observation")
            if not action or not expected:
                raise ValueError(f"Test case {case.get('id')} step {index} is incomplete")
            row = sheet.max_row + 1
            values = [
                case.get("scenario_id") if index == 1 else None,
                case.get("id") if index == 1 else None,
                case.get("title") if index == 1 else None,
                case.get("prerequisites") if index == 1 else None,
                f"{index}. {action}", expected,
                (f"{_readable((run.get('execution') or {}).get('evidence_classification'))} "
                 f"execution: {_readable(result.get('status'))}") if index == 1 and result else None,
                {"PASS": "Pass", "FAIL": "Fail", "BLOCKED": "Blocked",
                 "SKIPPED_NO_INVENTORY": "Skipped No Inventory"}.get(result.get("status"), "Not Executed")
                if index == 1 else None,
                None, remarks if index == 1 else None,
            ]
            for col, value in enumerate(values, 1):
                cell = sheet.cell(row, col)
                cell._style = copy((first_styles if index == 1 else next_styles)[col - 1])
                cell.value = _readable(value) if value is not None else None
            sheet.row_dimensions[row].height = first_height if index == 1 else next_height
    last = max(sheet.max_row, 2)
    sheet.auto_filter.ref = f"A1:J{last}"
    validation = sheet.data_validations.dataValidation[0]
    validation.formula1 = '"Pass,Fail,Blocked,Not Executed,Skipped No Inventory"'
    validation.sqref = f"H2:H{last}"
    original_rules = [copy(rule) for region in sheet.conditional_formatting
                      for rule in sheet.conditional_formatting[region]]
    sheet.conditional_formatting._cf_rules.clear()
    for rule in original_rules:
        sheet.conditional_formatting.add(f"H2:H{last}", rule)
    for value, color in (("Blocked", "FCE4D6"), ("Not Executed", "E7E6E6"),
                         ("Skipped No Inventory", "DDEBF7")):
        sheet.conditional_formatting.add(
            f"H2:H{last}", CellIsRule(operator="equal", formula=[f'"{value}"'],
                                      fill=PatternFill(fill_type="solid", fgColor=color)),
        )

    _replace_rows(workbook["RTM"], [
        [index, item.get("requirement_id"), item.get("description"), item.get("scenario_ids"),
         item.get("test_case_ids"), ""]
        for index, item in enumerate(rtm.get("rows", []), 1)
    ])
    return workbook
