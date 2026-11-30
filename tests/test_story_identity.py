import json

import pytest

from agent_platform.orchestration.graph import build_graph
from agent_platform.services.story_identity import identity_version
from run_local_demo import run_replay


FIRST_CRITERION = "The search results show flights for the selected route."
SECOND_CRITERION = "Each result displays the applicable fare."
INSERTED_CRITERION = "The results can be sorted by departure time."


def generate(root, number, criteria):
    run = f"RUN-20261119-{number:06d}"
    with identity_version(root, "KEY-1", run) as version:
        result = build_graph(version).invoke({
            "run_id": run, "selected_stories": ["KEY-1"], "acceptance_criteria": criteria,
        })
        return result, version.manifest()


def statuses(manifest):
    return {entry["case_id"]: entry["status"] for entry in manifest["cases"]}


def test_versioned_source_edits_insertion_and_retirement(tmp_path):
    original, m1 = generate(tmp_path, 1, ["AC12: " + FIRST_CRITERION])
    case = next(item for item in original["cases"] if item["acceptance_criteria_ids"])
    assert set(statuses(m1).values()) == {"ADDED"}
    unchanged = dict.fromkeys(statuses(m1), "UNCHANGED")
    assert m1["baseline_run_id"] is None

    changed, m2 = generate(
        tmp_path, 2, [INSERTED_CRITERION, "AC12: " + FIRST_CRITERION]
    )
    other = next(item for item in changed["cases"] if item["id"] not in unchanged)
    assert statuses(m2) == {**unchanged, other["id"]: "ADDED"}
    assert m2["baseline_run_id"] == original["run_id"]
    changed_case = next(item for item in changed["cases"] if item["id"] == case["id"])
    assert changed_case["requirement_ids"] == case["requirement_ids"]
    assert changed_case["scenario_id"] == case["scenario_id"]

    edited, m3 = generate(tmp_path, 3, ["AC12: " + SECOND_CRITERION])
    assert next(
        item["id"]
        for item in edited["requirements"]
        if item["description"] == SECOND_CRITERION
    ) in case["requirement_ids"]
    assert statuses(m3) == {**unchanged, case["id"]: "MODIFIED", other["id"]: "RETIRED"}
    restored, m4 = generate(
        tmp_path, 4, [INSERTED_CRITERION, "AC12: " + SECOND_CRITERION]
    )
    replacement = next(item for item in restored["cases"] if item["id"] not in unchanged)
    assert replacement["id"] != other["id"]
    assert replacement["scenario_id"] != other["scenario_id"]
    assert set(replacement["requirement_ids"]).isdisjoint(other["requirement_ids"])
    assert statuses(m4) == {**unchanged, replacement["id"]: "ADDED"}

    isolated, new = generate(
        tmp_path / "independent", 4, ["AC12: " + FIRST_CRITERION]
    )
    assert isolated["cases"] == original["cases"]
    assert new["version"] == 1


def test_conflicting_identity_evidence_rolls_back(tmp_path):
    criteria = [
        "AC12: " + FIRST_CRITERION,
        "AC13: " + SECOND_CRITERION,
    ]
    original, _ = generate(tmp_path, 1, criteria)
    with pytest.raises(ValueError, match="Ambiguous"):
        generate(tmp_path, 2, ["AC12: " + FIRST_CRITERION, "AC12: " + SECOND_CRITERION])
    result, manifest = generate(tmp_path, 2, criteria)
    assert manifest["version"] == 2 and manifest["baseline_run_id"] == original["run_id"]
    assert set(statuses(manifest).values()) == {"UNCHANGED"}
    assert result["cases"] == original["cases"]
    with pytest.raises(FileExistsError):
        generate(tmp_path, 2, criteria)


def test_demo_publishes_manifest_without_overwriting_history(tmp_path):
    first = run_replay(run_id="RUN-20261119-090001", output_root=tmp_path)
    path = tmp_path / first["artifacts"]["change_impact"]
    before = path.read_bytes()
    second = run_replay(run_id="RUN-20261119-090002", output_root=tmp_path)
    manifest = json.loads((tmp_path / second["artifacts"]["change_impact"]).read_bytes())
    assert manifest == second["change_impact"]
    assert manifest["baseline_run_id"] == first["run_id"]
    assert set(statuses(manifest).values()) == {"UNCHANGED"}
    with pytest.raises(FileExistsError):
        run_replay(run_id=first["run_id"], output_root=tmp_path)
    assert path.read_bytes() == before
