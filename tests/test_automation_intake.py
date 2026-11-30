import json

import pytest

from agent_platform.mcp_servers import artifact_mcp_server
from agent_platform.services.automation_intake import assess_intake
from tests.test_automation_artifacts import CASE, REQUIREMENT, RUN_ID, SCENARIO, STORY
from run_local_demo import run_replay
from ui import app as dashboard


def _case():
    return {
        **CASE,
        "status": "Ready",
        "automation_candidate": True,
        "automation_classification": "Automatable",
        "expected_result": "The search form is visible.",
        "test_data_strategy": {"source": "DYNAMIC_RUNTIME"},
        "steps": [{"step_number": 1, "action": "Open the search form", "expected_observation": "The form is visible."}],
    }


def _assessment(case):
    return assess_intake({
        "requirements": [REQUIREMENT], "scenarios": [SCENARIO], "test_cases": [case]
    })["cases"][0]


def test_live_key6_project_generated_source_is_valid():
    from agent_platform.services.agent4_live_key6 import _build_files

    import ast
    files = _build_files("RUN-20261121-194002")
    test_source = files["tests/test_live_irctc.py"].decode("utf-8")
    conftest = files["conftest.py"].decode("utf-8")
    ast.parse(test_source)
    ast.parse(conftest)
    assert "test_live_public_search_results" in test_source
    assert "field.send_keys(city)" in test_source
    assert 'select_city(locators["origin"], "Mumbai", "BOM")' in test_source
    assert 'select_city(locators["destination"], "New Delhi", "DEL")' in test_source
    assert "search_button.click()" in test_source
    assert "departure_date = date.today() + timedelta(days=3)" in test_source
    assert '"departure_offset_days": 3' in test_source
    assert "expected_departure = departure_date.isoformat()" in test_source
    assert "driver.save_screenshot" in test_source
    click_lines = [
        line.strip() for line in test_source.splitlines()
        if ".click()" in line
    ]
    assert click_lines == [
        "passenger_field.click()",
        "option.click()",
        "departure_field.click()",
        "target_month_row.click()",
        "wait.until(selectable_departure_day).click()",
        "search_button.click()",
    ]
    assert "BOOK NOW" not in test_source
    assert "login" not in test_source.casefold()
    assert "dialog" not in test_source.casefold()
    assert "TemporaryDirectory" in conftest
    assert "--user-data-dir=" in conftest


def test_jira_test_data_strategy_is_approved_for_agent4_intake():
    result = _assessment({**_case(), "test_data_strategy": {"source": "JIRA"}})
    assert result["status"] == "CANDIDATE_REQUIRES_REVIEW"
    assert not any(item["code"] == "A4-EXC-006" for item in result["reasons"])


def test_candidate_still_requires_review():
    result = _assessment(_case())
    assert result["status"] == "CANDIDATE_REQUIRES_REVIEW"
    assert not result["reasons"]


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"status": "Needs clarification"}, "A4-EXC-001"),
        ({"automation_candidate": False}, "A4-EXC-002"),
        ({"automation_classification": "Manual"}, "A4-EXC-003"),
        ({"automation_classification": "Partially Automatable"}, "A4-EXC-003"),
        ({"steps": []}, "A4-EXC-004"),
        ({"expected_result": ""}, "A4-EXC-005"),
        ({"test_data_strategy": None}, "A4-EXC-006"),
        ({"requirement_ids": []}, "A4-EXC-007"),
        ({"steps": [{"step_number": 1, "action": "Enter password", "expected_observation": "Submitted"}]}, "A4-EXC-008"),
    ],
)
def test_exclusions_include_reason_codes(change, code):
    result = _assessment({**_case(), **change})
    assert result["status"] == "EXCLUDED"
    assert code in {item["code"] for item in result["reasons"]}
    assert all(item["required_action"] for item in result["reasons"])


def test_broken_traceability_excludes_only_affected_case():
    cases = [
        _case(),
        {**_case(), "id": "KEY-1-TC-002", "scenario_id": "KEY-1-TS-MISSING"},
        {**_case(), "id": "KEY-1-TC-003", "requirement_ids": ["KEY-1-AC-999"]},
    ]
    intake = assess_intake({
        "requirements": [REQUIREMENT], "scenarios": [SCENARIO], "test_cases": cases,
    }, upstream_artifact_id="ART-12345")
    assert intake["candidate_count"] == 1
    assert intake["excluded_count"] == 2
    assert intake["cases"][0]["status"] == "CANDIDATE_REQUIRES_REVIEW"
    for item in intake["cases"][1:]:
        assert item["upstream_artifact_id"] == "ART-12345"
        assert "A4-EXC-007" in {reason["code"] for reason in item["reasons"]}


def test_scenario_with_missing_requirement_excludes_case():
    result = assess_intake({
        "requirements": [REQUIREMENT],
        "scenarios": [{**SCENARIO, "requirement_ids": ["KEY-1-AC-001", "KEY-1-AC-999"]}],
        "test_cases": [_case()],
    })
    assert "A4-EXC-007" in {reason["code"] for reason in result["cases"][0]["reasons"]}


def test_artifact_mcp_tools_share_verified_store(tmp_path, monkeypatch):
    monkeypatch.setattr(artifact_mcp_server, "RUNS_ROOT", tmp_path)
    (tmp_path / RUN_ID).mkdir()
    refs = [
        artifact_mcp_server.save_automation_input(RUN_ID, STORY, kind, json.dumps([item]))
        for kind, item in (("requirements", REQUIREMENT), ("scenarios", SCENARIO), ("test_cases", CASE))
    ]
    bundle = json.loads(artifact_mcp_server.load_automation_input_bundle(*refs))
    assert bundle["test_cases"][0]["id"] == CASE["id"]


def test_replay_exposes_assessment_not_approval(tmp_path, monkeypatch):
    run = run_replay("KEY-1", "RUN-20261118-120001", tmp_path)
    intake = run["automation"]["intake"]
    assert intake["status"] == "STRUCTURAL_SCREENING_COMPLETE"
    assert len(intake["cases"]) == len(run["cases"])
    assert run["execution"]["status"] == "NOT_ELIGIBLE"
    assert run["automation"]["package_status"] == "NO_PACKAGE"
    assert run["automation"]["planning_status"] == "NOT_STARTED"
    assert run["automation"]["auto_approval_status"] == "NOT_EVALUATED"
    assert all(case["upstream_artifact_id"] == intake["input_artifacts"][2]["artifact_id"] for case in intake["cases"])
    assert (tmp_path / "runs" / run["run_id"] / "agent4" / "upstream-artifacts.sqlite3").is_file()
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    page = dashboard.app.test_client().get(f"/run/{run['run_id']}")
    assert page.status_code == 200
    assert b"Cases" in page.data
    assert b"NOT_STARTED" in page.data
    assert b"NO_PACKAGE" in page.data
    assert b"NOT_EVALUATED" in page.data
    response = dashboard.app.test_client().get(f"/run/{run['run_id']}/artifact/automation_intake")
    assert response.status_code == 200
    assert json.loads(response.data)["input_artifacts"] == intake["input_artifacts"]
    monkeypatch.setattr(artifact_mcp_server, "RUNS_ROOT", tmp_path / "runs")
    refs = [json.dumps(reference) for reference in intake["input_artifacts"]]
    bundle = json.loads(artifact_mcp_server.load_automation_input_bundle(*refs))
    assert bundle["test_cases"] == run["cases"]
