import json
import hashlib

import pytest

from agent_platform.mcp_servers import artifact_mcp_server
from agent_platform.models import TestSelectionRequest
from agent_platform.services.agent4_generalized_replay import (
    load_persisted_agent3_bundle,
    run_agent4_generalized_replay,
)
from support_agent3 import FIXTURE_RUN_ID, create_agent3_fixture


SELECTED_CASE_ID = "KEY-1-TC-004"
OTHER_CANDIDATE_ID = "KEY-1-TC-005"


def test_selection_contract_normalizes_priorities_and_rejects_unknown_suites():
    request = TestSelectionRequest(suite="p2+p1", priorities=["p4", "P0"])

    assert request.suite == "P1+P2"
    assert request.priorities == ["P0", "P4"]
    with pytest.raises(ValueError, match="Suite must be"):
        TestSelectionRequest(suite="P9")


def test_optional_selection_executes_only_the_selected_mapped_case(tmp_path, monkeypatch):
    fixture = create_agent3_fixture(tmp_path)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")

    result = run_agent4_generalized_replay(
        FIXTURE_RUN_ID,
        tmp_path,
        fixture,
        test_selection=TestSelectionRequest(
            suite="P1",
            test_case_ids=[SELECTED_CASE_ID],
        ),
    )

    assert [item["test_case_id"] for item in result["execution"]["results"]] == [SELECTED_CASE_ID]
    assert result["execution"]["pytest_node_ids"] == [
        f"tests/test_cases.py::test_agent3_case_replay[{SELECTED_CASE_ID}]"
    ]
    assert OTHER_CANDIDATE_ID not in result["agent5_execution_report"]["executed_test_case_ids"]
    assert result["automation"]["implemented_case_ids"] == [
        "KEY-1-TC-004", "KEY-1-TC-005", "KEY-1-TC-006",
    ]
    manifest_path = tmp_path / result["artifacts"]["selection_impact_manifest"]
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["selected_ids"] == [SELECTED_CASE_ID]
    assert manifest["executed_case_ids"] == [SELECTED_CASE_ID]
    assert manifest["selection_reasons"] == [
        {"test_case_id": SELECTED_CASE_ID, "reason_code": "EXPLICIT_SELECTION"}
    ]
    assert any(
        item["test_case_id"] == OTHER_CANDIDATE_ID
        for item in manifest["exclusions"]
    )


def test_selected_unchanged_case_forces_new_agent4_package_and_executes_only_its_node(
    tmp_path, monkeypatch
):
    fixture = create_agent3_fixture(tmp_path)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")
    source_root = tmp_path / "runs" / FIXTURE_RUN_ID
    source_hashes = {
        path.relative_to(source_root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in source_root.rglob("*")
        if path.is_file()
    }

    downstream_id = "RUN-20261119-120312"
    downstream_root = tmp_path / "runs" / downstream_id
    downstream_root.mkdir(parents=True)
    (downstream_root / "change-impact.json").write_text(
        json.dumps({
            "baseline_run_id": FIXTURE_RUN_ID,
            "regression_dependency_ids": [],
            "cases": [
                {"case_id": case["id"], "status": "UNCHANGED"}
                for case in fixture["cases"]
            ],
        }),
        encoding="utf-8",
    )
    downstream = {**fixture, "run_id": downstream_id}
    bundle = load_persisted_agent3_bundle(source_root, fixture)

    result = run_agent4_generalized_replay(
        downstream_id,
        tmp_path,
        downstream,
        source_bundle=bundle,
        test_selection=TestSelectionRequest(
            suite="SELECTED",
            test_case_ids=[SELECTED_CASE_ID],
        ),
    )

    assert result["status"] == "COMPLETED_WITH_WARNINGS"
    assert result["automation"]["planning_status"] == "PLAN_READY_WITH_EXCLUSIONS"
    assert result["automation"]["package_status"] == "REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED"
    assert result["automation"]["implemented_case_ids"] == [SELECTED_CASE_ID]
    assert result["execution"]["status"] == "PASSED"
    assert result["execution"]["pytest_node_ids"] == [
        f"tests/test_cases.py::test_agent3_case_replay[{SELECTED_CASE_ID}]"
    ]
    assert [item["test_case_id"] for item in result["execution"]["results"]] == [
        SELECTED_CASE_ID
    ]
    assert all(
        case_id not in result["agent5_execution_report"]["executed_test_case_ids"]
        for case_id in (OTHER_CANDIDATE_ID, "KEY-1-TC-006")
    )
    manifest = json.loads(
        (tmp_path / result["artifacts"]["selection_impact_manifest"]).read_text(
            encoding="utf-8"
        )
    )
    assert manifest["selected_ids"] == [SELECTED_CASE_ID]
    assert manifest["executed_case_ids"] == [SELECTED_CASE_ID]
    assert not any(
        item["reason_code"] == "NO_PYTEST_NODE_MAPPING"
        for item in manifest["exclusions"]
    )
    assert {
        path.relative_to(source_root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in source_root.rglob("*")
        if path.is_file()
    } == source_hashes


def test_unchanged_cases_keep_no_package_behavior_without_selection(tmp_path, monkeypatch):
    fixture = create_agent3_fixture(tmp_path)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")
    downstream_id = "RUN-20261119-120313"
    downstream_root = tmp_path / "runs" / downstream_id
    downstream_root.mkdir(parents=True)
    (downstream_root / "change-impact.json").write_text(
        json.dumps({
            "baseline_run_id": FIXTURE_RUN_ID,
            "regression_dependency_ids": [],
            "cases": [
                {"case_id": case["id"], "status": "UNCHANGED"}
                for case in fixture["cases"]
            ],
        }),
        encoding="utf-8",
    )

    result = run_agent4_generalized_replay(
        downstream_id,
        tmp_path,
        {**fixture, "run_id": downstream_id},
        source_bundle=load_persisted_agent3_bundle(
            tmp_path / "runs" / FIXTURE_RUN_ID,
            fixture,
        ),
    )

    assert result["status"] == "COMPLETED_UNCHANGED"
    assert result["automation"]["package_status"] == "NO_PACKAGE"
    assert result["execution"]["pytest_node_ids"] == []


def test_absent_selection_preserves_all_existing_agent5_cases(tmp_path, monkeypatch):
    fixture = create_agent3_fixture(tmp_path)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")

    result = run_agent4_generalized_replay(
        FIXTURE_RUN_ID,
        tmp_path,
        fixture,
    )

    assert [item["test_case_id"] for item in result["execution"]["results"]] == [
        "KEY-1-TC-004", "KEY-1-TC-005", "KEY-1-TC-006",
    ]
    assert "selection_impact_manifest" not in result["artifacts"]


def test_declared_dependencies_run_with_distinct_selection_manifest_reason(tmp_path, monkeypatch):
    fixture = create_agent3_fixture(tmp_path)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")

    result = run_agent4_generalized_replay(
        FIXTURE_RUN_ID,
        tmp_path,
        fixture,
        test_selection=TestSelectionRequest(
            suite="SELECTED",
            test_case_ids=[SELECTED_CASE_ID],
            dependency_ids=[OTHER_CANDIDATE_ID],
        ),
    )

    assert [item["test_case_id"] for item in result["execution"]["results"]] == [
        SELECTED_CASE_ID,
        OTHER_CANDIDATE_ID,
    ]
    manifest = json.loads(
        (tmp_path / result["artifacts"]["selection_impact_manifest"]).read_text(
            encoding="utf-8"
        )
    )
    assert manifest["selection_reasons"] == [
        {"test_case_id": SELECTED_CASE_ID, "reason_code": "EXPLICIT_SELECTION"},
        {"test_case_id": OTHER_CANDIDATE_ID, "reason_code": "DEPENDENCY_REGRESSION"},
    ]


@pytest.mark.parametrize(
    ("case_id", "unmapped"),
    [
        ("KEY-1-TC-UNKNOWN", False),
        ("KEY-1-TC-999", True),
    ],
)
def test_unknown_or_unmapped_selection_fails_before_agent5_execution(
    tmp_path, monkeypatch, case_id, unmapped
):
    fixture = create_agent3_fixture(tmp_path)
    monkeypatch.setattr(artifact_mcp_server, "DB_PATH", tmp_path / "artifact-mcp.db")
    bundle = load_persisted_agent3_bundle(
        tmp_path / "runs" / FIXTURE_RUN_ID,
        fixture,
    )
    if unmapped:
        unlinked_case = dict(bundle["test_cases"][0])
        unlinked_case["id"] = case_id
        unlinked_case["requirement_ids"] = []
        bundle["test_cases"].append(unlinked_case)

    request = TestSelectionRequest(suite="SELECTED", test_case_ids=[case_id])
    expected_error = "not linked by any RTM row" if unmapped else "unknown test-case ID"

    with pytest.raises(ValueError, match=expected_error):
        run_agent4_generalized_replay(
            FIXTURE_RUN_ID,
            tmp_path,
            fixture,
            source_bundle=bundle,
            test_selection=request,
        )

    assert not (tmp_path / "runs" / FIXTURE_RUN_ID / "agent5" / "reports").exists()
