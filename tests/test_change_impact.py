import pytest

from agent_platform.services.agent4_generalized_replay import _impact_partition


CASES = [{"id": f"KEY-1-TC-{i:03d}"} for i in range(1, 5)]


def test_incremental_partition_executes_only_added_modified_and_dependencies():
    manifest = {
        "baseline_run_id": "RUN-20261118-144348",
        "cases": [
            {"case_id": CASES[0]["id"], "status": "UNCHANGED"},
            {"case_id": CASES[1]["id"], "status": "ADDED"},
            {"case_id": CASES[2]["id"], "status": "MODIFIED"},
            {"case_id": CASES[3]["id"], "status": "RETIRED"},
        ],
        "regression_dependency_ids": [CASES[0]["id"]],
    }

    impacted, regression, unchanged = _impact_partition(CASES, manifest)

    assert [case["id"] for case in impacted] == [CASES[1]["id"], CASES[2]["id"]]
    assert [case["id"] for case in regression] == [CASES[0]["id"]]
    assert unchanged == []


def test_first_run_executes_all_eligible_cases():
    assert _impact_partition(CASES, {"baseline_run_id": None, "cases": []}) == (CASES, [], [])


def test_manifest_missing_an_eligible_case_fails_closed():
    with pytest.raises(ValueError, match="missing candidate cases"):
        _impact_partition(CASES, {
            "baseline_run_id": "RUN-20261118-144348",
            "cases": [{"case_id": CASES[0]["id"], "status": "UNCHANGED"}],
        })
