import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

import pytest

from agent_platform.services import agent4_live_key6


RUN_ID = "RUN-20261122-031500"
TEST_CASE_ID = "KEY-7-TC-001"


def _write_live_artifacts(
    report_dir: Path,
    *,
    passed: bool,
    search_submitted: bool = True,
    terminal_state: str = "RESULTS_WITH_FLIGHT_CARDS",
    test_case_id: str = TEST_CASE_ID,
) -> None:
    report_dir.mkdir(parents=True, exist_ok=True)
    failures = 0 if passed else 1
    departure = (datetime.now().date() + timedelta(days=3)).isoformat()
    (report_dir / "junit.xml").write_text(
        '<testsuites><testsuite tests="1" failures="%s" errors="0" skipped="0" /></testsuites>'
        % failures,
        encoding="utf-8",
    )
    (report_dir / "pytest.html").write_text("<html>test report</html>", encoding="utf-8")
    (report_dir / "live-browser.json").write_text(
        json.dumps({
            "url": (
                "https://www.air.irctc.co.in/onewaytrip?"
                f"origin=BOM&destination=DEL&flight_depart_date={departure}"
            ) if terminal_state != "SEARCH_ERROR" else "https://www.air.irctc.co.in/",
            "profile_type": "TEMPORARY_ISOLATED",
            "public_search_submitted": search_submitted,
            "terminal_state": terminal_state,
        }),
        encoding="utf-8",
    )
    (report_dir / "live-search-preflight.json").write_text(
        json.dumps({
            "status": "PASS",
            "locators": {
                "origin": True,
                "destination": True,
                "departure_date": True,
                "trip_type": True,
                "passengers": True,
            },
            "form": {
                "trip_type": "One Way",
                "passengers": {"adults": 1, "children": 0, "infants": 0},
                "travel_class": "Economy",
            },
            "search_inputs": {
                "origin_code": "BOM",
                "destination_code": "DEL",
                "departure_offset_days": 3,
                "departure_date": departure,
            },
            "terminal_state": terminal_state,
        }),
        encoding="utf-8",
    )
    for suffix in ("search", "results"):
        (report_dir / f"{test_case_id}-{suffix}.png").write_bytes(b"fixture screenshot")


def _ready_search_case(story_id: str = "KEY-7") -> dict:
    return {
        "id": f"{story_id}-TC-001",
        "status": "Ready",
        "title": "Submit a valid one-way flight search",
        "automation_candidate": True,
        "expected_result": "The one-way search reaches the public Results page.",
        "test_data": {
            "tripType": "One Way",
            "sourceCity": "Mumbai",
            "sourceCode": "BOM",
            "destinationCity": "New Delhi",
            "destinationCode": "DEL",
            "departureOffset": 3,
            "adults": 1,
            "children": 0,
            "infants": 0,
            "travelClass": "Economy",
        },
        "steps": [{
            "action": "Run the public search and inspect the Results page.",
            "expected_observation": "The public Results page is displayed.",
        }],
    }


def _story_live_fixture(story_id: str) -> tuple[dict, dict]:
    sources = {
        "KEY-1": (
            "Test Data\none_way_mumbai_1: BOM to DEL, departure offset +3 days, "
            "1 adult, 0 children, 0 infants, Economy."
        ),
        "KEY-2": (
            "Test Data\nround_del_bom_1: DEL to BOM; departure +3 days; return +6 days; "
            "1 adult, 1 child, 0 infants; Economy."
        ),
        "KEY-3": (
            "Test Data\ntraveller_mix_maa_blr_1: One Way, MAA to BLR, "
            "departure offsets +3, +5, +7, +10 days; 2 adults, 1 child, 1 infant; "
            "Business, Economy fallback."
        ),
        "KEY-4": (
            "Test Data\nRun each as an independent example: BOM to BOM, "
            "MAA to MAA, and HYD to HYD."
        ),
        "KEY-5": (
            "Test Data\ndate_validation_hyd_goi: HYD to GOI; departure +10 days; "
            "invalid return +7 days."
        ),
        "KEY-6": (
            "Test Data\nresults_bom_del_1: One Way; BOM to DEL; departure +3 days; "
            "1 adult, 0 children, 0 infants; Economy."
        ),
        "KEY-7": "Test Data\nBOM to DEL one-way; departure offset +3 days.",
    }
    cases = {
        "KEY-1": _ready_search_case("KEY-1"),
        "KEY-2": {
            **_ready_search_case("KEY-2"),
            "title": "Submit a valid round-trip flight search",
        },
        "KEY-3": {
            **_ready_search_case("KEY-3"),
            "title": "Configure traveller counts and travel class",
        },
        "KEY-4": {
            **_ready_search_case("KEY-4"),
            "title": "Reject a search with identical source and destination airports",
        },
        "KEY-5": {
            **_ready_search_case("KEY-5"),
            "title": "Reject a return date earlier than departure",
        },
        "KEY-6": {
            **_ready_search_case("KEY-6"),
            "title": "Apply available results filters and verify matching cards",
        },
        "KEY-7": _ready_search_case("KEY-7"),
    }
    case = cases[story_id]
    return {
        "story_id": story_id,
        "source_issue": {"raw_description": sources[story_id]},
        "cases": [case],
    }, case


def test_agent4_live_validation_requires_live_pytest_and_browser_evidence(
    tmp_path, monkeypatch
):
    observed = {}

    def fake_run(command, **kwargs):
        observed["command"] = command
        observed["env"] = kwargs["env"]
        report_dir = Path(kwargs["env"]["AEROTEST_REPORT_DIR"])
        _write_live_artifacts(report_dir, passed=True)
        return subprocess.CompletedProcess(command, 0, "1 passed", "")

    monkeypatch.setattr(agent4_live_key6.subprocess, "run", fake_run)
    report, artifacts = agent4_live_key6._run_agent4_live_validation(
        run_id=RUN_ID,
        test_case_id=TEST_CASE_ID,
        pytest_node="tests/test_live_irctc.py::test_live_public_search_results",
        working=tmp_path / "working",
        validation_dir=tmp_path / "validation",
        run_root=tmp_path / "run",
    )

    assert report["status"] == "PASS"
    assert report["evidence_classification"] == "LIVE"
    assert report["live_execution"] is True
    assert report["checks"]["public_irctc_host"] is True
    assert report["checks"]["public_search_terminal_state_observed"] is True
    assert report["checks"]["fresh_live_locators_verified"] is True
    assert report["checks"]["safe_form_defaults_verified"] is True
    assert report["checks"]["source_backed_search_scope_verified"] is True
    assert report["search_outcome"] == "RESULTS_WITH_FLIGHT_CARDS"
    assert report["checks"]["isolated_chrome_profile"] is True
    assert report["checks"]["public_search_submitted"] is True
    assert report["checks"]["all_live_search_screenshots_captured"] is True
    assert observed["env"]["AEROTEST_RUN_ROOT"] == str(tmp_path / "run")
    assert "-m" in observed["command"] and "pytest" in observed["command"]
    assert "manifests/agent4-live-validation.json" in artifacts
    assert len([name for name in artifacts if name.endswith(".png")]) == 2


def test_failed_agent4_live_validation_records_failure_without_creating_packages(
    tmp_path, monkeypatch
):
    run_root = tmp_path / "runs" / RUN_ID
    run_root.mkdir(parents=True)
    (run_root / "run.json").write_text(
        json.dumps({
            "run_id": RUN_ID,
            "story_id": "KEY-7",
            "created_at": "2026-11-22T03:15:00Z",
            "status": "AUTOMATION_PLAN_PENDING",
            "requirements": [],
            "scenarios": [],
            "source_issue": {
                "raw_description": "BOM to DEL one-way; departure offset +3 days."
            },
            "automation": {"locator_verification_mode": "VERIFIED_LIVE"},
            "cases": [_ready_search_case()],
        }),
        encoding="utf-8",
    )

    def fake_run(command, **kwargs):
        if "compileall" in command or "--collect-only" in command:
            return subprocess.CompletedProcess(command, 0, "", "")
        _write_live_artifacts(
            Path(kwargs["env"]["AEROTEST_REPORT_DIR"]),
            passed=False,
            search_submitted=False,
        )
        return subprocess.CompletedProcess(command, 1, "1 failed", "")

    monkeypatch.setattr(agent4_live_key6.subprocess, "run", fake_run)
    with pytest.raises(RuntimeError, match="no package was created"):
        agent4_live_key6.run_live_irctc_key6(RUN_ID, tmp_path)

    updated = json.loads((run_root / "run.json").read_text(encoding="utf-8"))
    assert updated["mode"] == "live"
    assert updated["status"] == "LIVE_AGENT4_VALIDATION_FAILED"
    assert updated["automation"]["live_locator_validation_status"] == "FAIL"
    assert updated["automation"]["package_status"] == "NO_PACKAGE"
    assert updated["automation"]["agent5_handoff_status"] == "NOT_EXECUTED"
    assert updated["execution"]["status"] == "FAILED"
    assert updated["execution"]["live_execution"] is True
    assert updated["execution"]["public_search_submitted"] is False
    assert updated["report"]["status"] == "NOT_EXECUTED"
    assert updated["agent_evidence_classification"]["agent4"] == "LIVE"
    assert updated["agent_evidence_classification"]["agent5"] == "NOT_EXECUTED"
    assert updated["agent_evidence_classification"]["agent6"] == "NOT_EXECUTED"
    assert updated["artifacts"]["pytest_html"] == (
        f"runs/{RUN_ID}/agent4/live-validation/pytest.html"
    )
    assert not list((run_root / "agent4").glob("*.zip"))


def test_live_plan_zip_is_metadata_only_and_validation_is_packaged(tmp_path, monkeypatch):
    run_root = tmp_path / "runs" / RUN_ID
    run_root.mkdir(parents=True)
    (run_root / "run.json").write_text(
        json.dumps({
            "run_id": RUN_ID,
            "story_id": "KEY-7",
            "created_at": "2026-11-22T03:15:00Z",
            "status": "AUTOMATION_PLAN_PENDING",
            "requirements": [],
            "scenarios": [],
            "source_issue": {
                "raw_description": "BOM to DEL one-way; departure offset +3 days."
            },
            "automation": {"locator_verification_mode": "VERIFIED_LIVE"},
            "cases": [_ready_search_case()],
        }),
        encoding="utf-8",
    )

    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if "compileall" in command or "--collect-only" in command:
            return subprocess.CompletedProcess(command, 0, "", "")
        _write_live_artifacts(
            Path(kwargs["env"]["AEROTEST_REPORT_DIR"]),
            passed=True,
        )
        return subprocess.CompletedProcess(command, 0, "1 passed", "")

    monkeypatch.setattr(agent4_live_key6.subprocess, "run", fake_run)
    result = agent4_live_key6.run_live_irctc_key6(RUN_ID, tmp_path)

    assert sum(agent4_live_key6.STORY_LIVE_PYTEST_NODE in command for command in commands) == 1
    assert result["execution"]["execution_count"] == 1
    assert result["execution"]["evidence_case_ids"] == [TEST_CASE_ID]
    assert result["agent5_execution_report"]["status"] == "PASSED"
    assert result["agent5_execution_report"]["live_execution"] is True
    assert result["agent5_execution_report"]["executed_test_case_ids"] == [
        TEST_CASE_ID
    ]
    assert result["agent5_execution_report"]["reused_without_execution"] == []
    assert result["report"]["status"] == "PARTIAL"
    assert result["report"]["evidence_classification"] == "MIXED"
    assert "Agents 1-3 are REPLAY; Agents 4-6 are LIVE" in result["report"]["summary"]
    assert result["agent_evidence_classification"] == {
        "agent1": "REPLAY",
        "agent2": "REPLAY",
        "agent3": "REPLAY",
        "agent4": "LIVE",
        "agent5": "LIVE",
        "agent6": "LIVE",
    }
    artifacts = result["artifacts"]
    assert artifacts["live_case_selection"] == (
        f"runs/{RUN_ID}/agent4/live-case-selection.json"
    )
    assert artifacts["agent4_live_locator_validation"] == (
        f"runs/{RUN_ID}/agent4/live-validation/locator-validation.json"
    )
    selection = json.loads(
        (tmp_path / artifacts["live_case_selection"]).read_text(encoding="utf-8")
    )
    assert selection["status"] == "SELECTED"
    assert selection["fresh_live_locator_preflight_required"] is True
    assert selection["mapping"]["test_case_id"] == TEST_CASE_ID
    assert selection["mapping"]["pytest_node_id"] == agent4_live_key6.STORY_LIVE_PYTEST_NODE
    executive_summary = json.loads(
        (tmp_path / artifacts["executive_summary"]).read_text(encoding="utf-8")
    )
    assert executive_summary["evidence_classification"] == "MIXED"
    assert executive_summary["coverage_status"] == "PARTIAL"
    assert executive_summary["live_execution"] is True
    agent6_report = json.loads(
        (tmp_path / artifacts["agent6_execution_report"]).read_text(encoding="utf-8")
    )
    assert agent6_report["evidence_classification"] == "MIXED"
    assert agent6_report["execution_evidence_classification"] == "LIVE"
    assert agent6_report["agent_evidence_classification"]["agent1"] == "REPLAY"
    agent5_report_path = tmp_path / artifacts["agent5_execution_report"]
    assert agent5_report_path.is_file()
    persisted_agent5_report = json.loads(
        agent5_report_path.read_text(encoding="utf-8")
    )
    assert persisted_agent5_report == result["agent5_execution_report"]
    manifest = json.loads(
        (tmp_path / artifacts["evidence_manifest"]).read_text(encoding="utf-8")
    )
    assert manifest["case_ids"] == [TEST_CASE_ID]
    assert (
        f"agent5/live-reports/{agent5_report_path.name}"
        in manifest["files"]
    )
    rtm = json.loads(
        (tmp_path / artifacts["rtm"]).read_text(encoding="utf-8")
    )
    assert rtm["summary"]["metrics"]["evidence_completeness"] == {
        "numerator": 1,
        "denominator": 1,
        "percent": 100.0,
    }
    plan_zip = tmp_path / artifacts["agent4_live_plan_zip"]
    executable_zip = tmp_path / artifacts["agent4_live_executable_zip"]
    with ZipFile(plan_zip) as archive:
        plan_names = archive.namelist()
        assert not any(name.endswith(".py") for name in plan_names)
        assert "PACKAGE_CLASSIFICATION.json" in plan_names
        assert "manifests/agent4-live-validation.json" in plan_names
    with ZipFile(executable_zip) as archive:
        executable_names = archive.namelist()
        assert "tests/test_live_irctc.py" in executable_names
        assert "manifests/agent4-live-validation.json" in executable_names
        assert "manifests/test-case-script-mapping.json" in executable_names
        mapping = json.loads(
            archive.read("manifests/test-case-script-mapping.json")
        )
        assert mapping["test_case_id"] == TEST_CASE_ID
        assert mapping["pytest_node_id"] == agent4_live_key6.STORY_LIVE_PYTEST_NODE
        validation = json.loads(
            archive.read("manifests/agent4-live-validation.json")
        )
        assert validation["evidence_classification"] == "LIVE"
        assert validation["status"] == "PASS"


@pytest.mark.parametrize(
    "story_id",
    ["KEY-1", "KEY-2", "KEY-3", "KEY-4", "KEY-5", "KEY-6", "KEY-7"],
)
def test_story_live_scope_maps_to_ready_case_and_compilable_script(story_id):
    run, case = _story_live_fixture(story_id)
    scope = agent4_live_key6._resolve_live_scope(run)
    candidates = agent4_live_key6._evaluate_story_live_cases(run, scope)
    selected = next(candidate for candidate in candidates if candidate["eligible"])
    files = agent4_live_key6._build_story_live_files(story_id, case["id"], scope)

    compile(files["tests/test_live_irctc.py"].decode("utf-8"), "test_live_irctc.py", "exec")
    mapping = json.loads(files["live-scope.json"])
    assert selected["test_case_id"] == case["id"]
    assert selected["capability"] == scope["capability"]
    assert mapping["story_id"] == story_id
    assert mapping["test_case_id"] == case["id"]
    assert mapping["origin_code"] == scope["origin_code"]
    assert mapping["destination_code"] == scope["destination_code"]
    if story_id == "KEY-6":
        assert scope["capability"] == "RESULTS_PAGE_SEARCH_PREFLIGHT"
        assert selected["coverage_scope"] == (
            "Public search and Results-page terminal-state preflight only."
        )
        assert "results filters" in selected["not_validated"]


def test_live_search_validation_rejects_non_search_ready_cases(tmp_path):
    run_root = tmp_path / "runs" / RUN_ID
    run_root.mkdir(parents=True)
    run_path = run_root / "run.json"
    run_path.write_text(json.dumps({
        "run_id": RUN_ID,
        "story_id": "KEY-7",
        "mode": "replay",
        "status": "AUTOMATION_PLAN_PENDING",
        "source_issue": {
            "raw_description": "BOM to DEL one-way; departure offset +3 days."
        },
        "cases": [
            {"id": "KEY-7-TC-005", "title": "Retrieve and validate displayed fare cards", "status": "Ready"},
            {"id": "KEY-7-TC-006", "title": "Open the login popup from the selected fare card", "status": "Ready"},
            {"id": "KEY-7-TC-015", "title": "Apply available results filters and verify matching cards", "status": "Ready"},
            {"id": "KEY-7-TC-003", "title": "Select a displayed flight dynamically and capture its details", "status": "Ready"},
            {
                "id": "KEY-7-TC-002",
                "title": "Submit a valid one-way flight search",
                "status": "Ready",
                "automation_candidate": True,
                "expected_result": "The one-way search reaches the Results page.",
            },
        ],
    }), encoding="utf-8")

    with pytest.raises(ValueError, match="BLOCKED_CASE_SCRIPT_MISMATCH"):
        agent4_live_key6.run_live_irctc_key6(RUN_ID, tmp_path)

    updated = json.loads((run_root / "run.json").read_text(encoding="utf-8"))
    selection = json.loads(
        (run_root / "agent4" / "live-case-selection.json").read_text(encoding="utf-8")
    )
    assert updated["status"] == "BLOCKED_CASE_SCRIPT_MISMATCH"
    assert updated["mode"] == "replay"
    assert selection["execution_started"] is False
    assert {candidate["test_case_id"] for candidate in selection["evaluated_candidates"]} == {
        "KEY-7-TC-005",
        "KEY-7-TC-006",
        "KEY-7-TC-015",
        "KEY-7-TC-003",
        "KEY-7-TC-002",
    }
    assert all(not candidate["eligible"] for candidate in selection["evaluated_candidates"])
    assert all(
        candidate["locator_verification"] == "FRESH_LIVE_PREFLIGHT_REQUIRED"
        for candidate in selection["evaluated_candidates"]
    )
    assert any(
        "CASE_CAPABILITY_MISMATCH" in candidate["rejection_reasons"]
        for candidate in selection["evaluated_candidates"]
    )
    incomplete_search = next(
        candidate
        for candidate in selection["evaluated_candidates"]
        if candidate["test_case_id"] == "KEY-7-TC-002"
    )
    assert "TEST_STEPS_OR_OBSERVATIONS_MISSING" in incomplete_search["rejection_reasons"]
    assert "LOCATORS_NOT_LIVE_VERIFIED" not in incomplete_search["rejection_reasons"]


def test_live_search_eligibility_uses_source_backed_key1_route_and_date():
    case = _ready_search_case("KEY-1")
    case["test_data"] = {}
    run = {
        "story_id": "KEY-1",
        "source_issue": {
            "raw_description": (
                "Scope\nTrip type is One Way.\n"
                "one_way_mumbai_1: BOM to DEL, departure offset +3 days, "
                "1 adult, 0 children, 0 infants, Economy.\n"
                "one_way_chennai_2: MAA to BLR, departure offset +5 days, "
                "2 adults, 1 child, 0 infants, Business.\n"
            ),
        },
        "cases": [case],
    }

    candidates = agent4_live_key6._evaluate_public_search_cases(
        run,
        require_verified_live_locators=False,
    )

    assert candidates[0]["eligible"] is True
    assert candidates[0]["test_case_id"] == "KEY-1-TC-001"


def test_key6_results_filter_source_supplies_public_search_scope():
    run = {
        "story_id": "KEY-6",
        "source_issue": {
            "raw_description": (
                "results_bom_del_1: One Way; BOM to DEL; departure +3 days; "
                "1 adult, 0 children, 0 infants; Economy."
            ),
        },
        "cases": [{
            "id": "KEY-6-TC-003",
            "status": "Ready",
            "title": "Apply available results filters and verify matching cards",
            "automation_candidate": True,
            "expected_result": "Available filter values are discovered from public rendered results.",
        }],
    }

    candidates = agent4_live_key6._evaluate_public_search_cases(
        run,
        require_verified_live_locators=False,
    )

    assert candidates[0]["eligible"] is True
    assert candidates[0]["test_case_id"] == "KEY-6-TC-003"
    assert candidates[0]["rejection_reasons"] == []


def test_live_search_eligibility_blocks_passenger_configuration_case():
    case = _ready_search_case("KEY-3")
    case["title"] = "Configure traveller counts and travel class"
    run = {"story_id": "KEY-3", "cases": [case]}

    candidates = agent4_live_key6._evaluate_public_search_cases(
        run,
        require_verified_live_locators=False,
    )

    assert candidates[0]["eligible"] is False
    assert "PASSENGER_INTERACTION_OUT_OF_SCOPE" in candidates[0]["rejection_reasons"]


@pytest.mark.parametrize("terminal_state", ["NO_FLIGHTS", "SEARCH_ERROR"])
def test_agent4_accepts_observable_no_flights_and_search_error_outcomes(
    tmp_path, monkeypatch, terminal_state
):
    def fake_run(command, **kwargs):
        report_dir = Path(kwargs["env"]["AEROTEST_REPORT_DIR"])
        _write_live_artifacts(
            report_dir, passed=True, terminal_state=terminal_state
        )
        return subprocess.CompletedProcess(command, 0, "1 passed", "")

    monkeypatch.setattr(agent4_live_key6.subprocess, "run", fake_run)
    report, _ = agent4_live_key6._run_agent4_live_validation(
        run_id=RUN_ID,
        test_case_id=TEST_CASE_ID,
        pytest_node="tests/test_live_irctc.py::test_live_public_search_results",
        working=tmp_path / "working",
        validation_dir=tmp_path / "validation",
        run_root=tmp_path / "run",
    )

    assert report["status"] == "PASS"
    assert report["search_outcome"] == terminal_state
    assert report["checks"]["public_search_terminal_state_observed"] is True


def test_source_description_supplies_search_scope_but_live_preflight_is_still_required():
    run = {
        "source_issue": {
            "raw_description": (
                "BOM to DEL one-way; departure offset +3 days."
            )
        },
        "automation": {"locator_verification_mode": "VERIFIED_REPLAY_FIXTURE"},
        "cases": [{
            "id": "KEY-7-TC-037",
            "status": "Ready",
            "title": "Submit a valid one-way flight search",
            "automation_candidate": True,
            "expected_result": "The search reaches Results or a visible search error.",
        }],
    }

    candidate = agent4_live_key6._evaluate_public_search_cases(
        run, require_verified_live_locators=False
    )[0]
    strict_candidate = agent4_live_key6._evaluate_public_search_cases(run)[0]

    assert candidate["eligible"] is True
    assert candidate["locator_verification"] == "FRESH_LIVE_PREFLIGHT_REQUIRED"
    assert "LOCATORS_NOT_LIVE_VERIFIED" in strict_candidate["rejection_reasons"]


def test_live_attempt_cannot_be_retried(tmp_path, monkeypatch):
    run_root = tmp_path / "runs" / RUN_ID
    run_root.mkdir(parents=True)
    original = {
        "run_id": RUN_ID,
        "story_id": "KEY-7",
        "mode": "live",
        "status": "LIVE_AGENT4_VALIDATION_FAILED",
        "cases": [_ready_search_case()],
    }
    run_path = run_root / "run.json"
    run_path.write_text(json.dumps(original), encoding="utf-8")

    def forbidden_live_process(*args, **kwargs):
        raise AssertionError("A live run must not be invoked a second time.")

    monkeypatch.setattr(agent4_live_key6.subprocess, "run", forbidden_live_process)
    with pytest.raises(ValueError, match="already has a live attempt"):
        agent4_live_key6.run_live_irctc_key6(RUN_ID, tmp_path)

    assert json.loads(run_path.read_text(encoding="utf-8")) == original
