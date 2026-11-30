from openpyxl import load_workbook

from agent_platform.services.workbook_service import AgentWorkbookService
from run_local_demo import run_replay
from ui import app as dashboard


EXPECTED_SHEETS = [
    "Index",
    "Test Requirements",
    "TEST SCENARIO",
    "TEST CASES",
    "DEFECT REPORT",
    "RTM",
    "Agent 1 Output",
    "Agent 2 Output",
    "Agent 3 Output",
    "Agent 4 Automation",
    "Agent 5 Execution",
    "Agent 6 Report",
    "Defect Lifecycle",
    "Orchestration Graph",
    "Evidence Manifest",
    "Agent 6 Extent",
    "Run Audit",
]


def test_replay_creates_six_agent_workbook_with_run_artifact(tmp_path):
    result = run_replay("KEY-1", "RUN-20261117-134901", tmp_path)
    workbook_path = tmp_path / result["artifacts"]["agent_workbook"]
    rtm_path = tmp_path / result["artifacts"]["rtm_excel"]
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    rtm_workbook = load_workbook(rtm_path, read_only=True, data_only=True)

    assert workbook.sheetnames == EXPECTED_SHEETS
    assert workbook["Agent 1 Output"]["A1"].value == "Requirement ID"
    assert workbook["Agent 2 Output"]["A1"].value == "Scenario ID"
    assert workbook["Agent 3 Output"]["D1"].value == "Test Case ID"
    assert workbook["Agent 4 Automation"]["A1"].value == "Serial No."
    assert workbook["Agent 5 Execution"]["A1"].value == "Field or Test Case ID"
    assert workbook["Agent 6 Report"]["A1"].value == "Run Summary"
    graph = workbook["Orchestration Graph"]
    assert graph["C2"].value == "Agent 1 · Requirements"
    assert graph["D2"].value == "COMPLETED"
    assert graph["C7"].value == "Agent 6 · Reporting"
    assert graph["B8"].value == "HANDOFF"
    assert workbook["Agent 4 Automation"]["F2"].value == result["automation"]["intake"]["cases"][0]["status"]
    assert workbook["Agent 4 Automation"]["X2"].value == "No"
    assert workbook["Agent 4 Automation"]["D2"].value in {case["id"] for case in result["cases"]}
    assert workbook["Agent 5 Execution"]["B11"].value == "NOT_ELIGIBLE"
    assert "no structurally possible" in workbook["Agent 5 Execution"]["B8"].value.lower()
    assert workbook["Agent 5 Execution"]["B9"].value == "Not assessed"
    assert any(
        row[0] == "Requirement ID"
        for row in workbook["Agent 6 Report"].iter_rows(values_only=True)
    )
    assert rtm_workbook.sheetnames == ["Summary", "Requirement RTM"]
    assert rtm_workbook["Summary"]["A1"].value == "Coverage Metric"
    assert rtm_workbook["Requirement RTM"]["A1"].value == "Requirement ID"
    workbook.close()
    rtm_workbook.close()


def test_workbook_expands_case_steps_and_data_fields(tmp_path):
    result = run_replay(
        "KEY-3", "RUN-20261118-102201", tmp_path,
        story_summary="Traveller selection",
        acceptance_criteria=["The traveller/class selector can be opened."],
    )
    workbook = load_workbook(tmp_path / result["artifacts"]["agent_workbook"])
    sheet = workbook["Agent 3 Output"]
    assert sheet.freeze_panes == "A2"
    assert sheet.sheet_view.showGridLines is False
    assert sheet.data_validations.count == 1
    assert len(sheet.conditional_formatting) == 1
    for case in result["cases"]:
        case_rows = []
        collecting = False
        for row in sheet.iter_rows(min_row=2, values_only=True):
            if row[3] == case["id"]:
                collecting = True
            if row[3] and row[3] != case["id"]:
                collecting = False
            if collecting:
                case_rows.append(row)
        step_rows = [
            row for row in case_rows
            if row[17] is not None or (row[18] and row[19])
        ]
        step_numbers = [
            row[17] if row[17] is not None else index
            for index, row in enumerate(step_rows, 1)
        ]
        assert step_numbers == list(range(1, len(case["steps"])+1))
        assert all(row[18] and row[19] for row in step_rows)
        assert all(not row[3] for row in case_rows[1:])
        assert not any(isinstance(value, str) and value.startswith("{") for row in case_rows for value in row)
    workbook.close()


def test_workbook_escapes_excel_formula_cells(tmp_path):
    workbook_path = AgentWorkbookService().generate(
        "RUN-20261117-134902",
        tmp_path,
        {
            "story_id": "KEY-1",
            "requirements": [
                {
                    "id": "KEY-1-AC-001",
                    "requirement_type": "AC",
                    "status": "Ready",
                    "source": "Acceptance criterion 1",
                    "description": "=HYPERLINK(\"https://example.test\")",
                }
            ],
        },
        {"summary": {}, "rows": []},
        {"summary": {}},
    )
    workbook = load_workbook(workbook_path, read_only=True, data_only=False)

    assert workbook["Agent 1 Output"]["F2"].value.startswith("'=")
    workbook.close()


def test_workbook_exposes_priority_reason_and_priority_distribution(tmp_path):
    run_id = "RUN-20261122-030301"
    run = {
        "run_id": run_id,
        "story_id": "KEY-7",
        "mode": "replay",
        "status": "COMPLETED",
        "created_at": "2026-11-22T03:03:01+05:30",
        "requirements": [],
        "scenarios": [],
        "cases": [{
            "id": "KEY-7-TC-001",
            "scenario_id": "KEY-7-TS-001",
            "title": "Filter flight results",
            "objective": "Apply an available filter.",
            "priority": "P2",
            "priority_reason": "Filters are supporting behavior for the primary search journey.",
            "priority_source": "BUSINESS_CRITICALITY_POLICY",
            "primary_testing_type": "FUNCTIONAL",
            "secondary_testing_types": ["UI", "REGRESSION"],
            "testing_type": "Functional",
            "status": "Ready",
            "steps": [{
                "step_number": 1,
                "action": "Apply an available filter.",
                "expected_observation": "Only matching flight cards remain.",
            }],
        }],
        "execution": {"status": "NOT_EXECUTED", "results": []},
        "automation": {"intake": {"cases": []}},
    }
    workbook_path = AgentWorkbookService().generate(
        run_id,
        tmp_path,
        run,
        {"rows": [], "summary": {}},
        {"summary": {"test_case_count": 1}},
    )
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    agent3 = workbook["Agent 3 Output"]
    agent3_headers = {
        cell.value: cell.column
        for cell in agent3[1]
        if cell.value is not None
    }

    assert agent3.cell(2, agent3_headers["Priority"]).value == "P2"
    assert agent3.cell(2, agent3_headers["Priority Reason"]).value.startswith(
        "Filters are supporting behavior"
    )
    assert agent3.cell(2, agent3_headers["Priority Source"]).value == (
        "BUSINESS_CRITICALITY_POLICY"
    )
    assert agent3.cell(2, agent3_headers["Primary Testing Type"]).value == "FUNCTIONAL"
    assert agent3.cell(2, agent3_headers["Secondary Testing Types"]).value == (
        "UI, REGRESSION"
    )

    agent4 = workbook["Agent 4 Automation"]
    agent4_headers = {
        cell.value: cell.column
        for cell in agent4[1]
        if cell.value is not None
    }
    assert agent4.cell(2, agent4_headers["Priority"]).value == "P2"
    assert agent4.cell(2, agent4_headers["Priority Reason"]).value.startswith(
        "Filters are supporting behavior"
    )

    agent6 = workbook["Agent 6 Report"]
    priority_summary = {
        row[0]: row[1]
        for row in agent6.iter_rows(min_row=2, values_only=True)
        if row[0] in {
            "P1 Test Cases",
            "P2 Test Cases",
            "P3 Test Cases",
            "Unassigned / Unsupported Priority",
        }
    }
    assert priority_summary == {
        "P1 Test Cases": 0,
        "P2 Test Cases": 1,
        "P3 Test Cases": 0,
        "Unassigned / Unsupported Priority": 0,
    }
    workbook.close()


def test_orchestration_graph_preserves_failed_and_not_executed_agents(tmp_path):
    run = {
        "run_id": "RUN-20261122-031502",
        "story_id": "KEY-7",
        "mode": "live",
        "status": "LIVE_AGENT4_VALIDATION_FAILED",
        "requirements": [{"id": "KEY-7-AC-001"}],
        "scenarios": [{"id": "KEY-7-TS-001"}],
        "cases": [{
            "id": "KEY-7-TC-002",
            "steps": [{
                "step_number": 1,
                "action": "Enter search inputs.",
                "expected_observation": "The search form accepts the inputs.",
            }],
        }],
        "agent_evidence_classification": {
            "agent1": "REPLAY",
            "agent2": "REPLAY",
            "agent3": "REPLAY",
            "agent4": "LIVE",
            "agent5": "NOT_EXECUTED",
            "agent6": "NOT_EXECUTED",
        },
        "automation": {
            "live_locator_validation_status": "FAIL",
            "agent5_handoff_status": "NOT_EXECUTED",
        },
        "execution": {
            "status": "FAILED",
            "execution_mode": "LIVE_BROWSER",
            "live_execution": True,
            "public_search_submitted": False,
        },
        "report": {"status": "NOT_EXECUTED"},
        "artifacts": {
            "agent5_execution_report": "runs/RUN-20261122-031502/agent5/live-reports/agent5-execution-report.json",
        },
    }
    workbook_path = AgentWorkbookService().generate(
        run["run_id"],
        tmp_path,
        run,
        {"rows": [], "summary": {}},
        {"summary": {}},
    )
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    graph = workbook["Orchestration Graph"]

    assert graph["D5"].value == "FAIL"
    assert graph["E5"].value == "LIVE"
    assert graph["D6"].value == "NOT_EXECUTED"
    assert graph["E6"].value == "NOT_EXECUTED"
    assert "agent5_execution_report" in graph["H6"].value
    assert graph["D7"].value == "NOT_EXECUTED"
    assert graph["E7"].value == "NOT_EXECUTED"
    workbook.close()


def test_workbook_records_completed_human_defect_review(tmp_path):
    run_id = "RUN-20261117-134904"
    defect_dir = tmp_path / run_id / "defects"
    defect_dir.mkdir(parents=True)
    (defect_dir / "pending.json").write_text(
        '[{"defect_id":"DEF-1","summary":"Reviewed observation",'
        '"severity":"Major","approval_status":"rejected",'
        '"reviewer":"User-directed via Copilot"}]',
        encoding="utf-8",
    )
    workbook_path = AgentWorkbookService().generate(
        run_id,
        tmp_path,
        {"story_id": "KEY-1", "requirements": [], "scenarios": [], "cases": []},
        {"summary": {}, "rows": []},
        {"summary": {}},
    )
    workbook = load_workbook(workbook_path, read_only=True, data_only=True)
    defect_sheet = workbook["DEFECT REPORT"]

    assert defect_sheet["B2"].value == "DEF-1"
    assert defect_sheet["H2"].value == "User-directed via Copilot"
    assert defect_sheet["J2"].value == "REJECTED"
    assert "Human intervention completed: rejected" in defect_sheet["K2"].value
    workbook.close()


def test_workbook_is_available_as_run_download(tmp_path, monkeypatch):
    result = run_replay("KEY-1", "RUN-20261117-134903", tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    response = client.get(
        f"/run/{result['run_id']}/artifact/agent_workbook"
    )
    rtm_response = client.get(
        f"/run/{result['run_id']}/artifact/rtm_excel"
    )

    assert response.status_code == 200
    assert rtm_response.status_code == 200
    assert response.mimetype == (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert response.data[:2] == b"PK"
    assert rtm_response.data[:2] == b"PK"
