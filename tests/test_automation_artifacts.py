import sqlite3

import pytest

from agent_platform.services.automation_artifacts import (
    AutomationArtifactStore,
    load_automation_inputs,
)


RUN_ID = "RUN-20261118-110001"
STORY = "KEY-1"
REQUIREMENT = {
    "id": "KEY-1-AC-001", "requirement_type": "AC",
    "description": "Open the search form", "source": "AC1",
}
SCENARIO = {
    "id": "KEY-1-TS-FUNC-001", "kind": "Functional", "name": "Search",
    "description": "Open the search form", "requirement_ids": ["KEY-1-AC-001"],
}
CASE = {
    "id": "KEY-1-TC-001", "scenario_id": "KEY-1-TS-FUNC-001",
    "requirement_ids": ["KEY-1-AC-001"], "title": "Open search",
    "objective": "Open the search form",
}


def _references(store):
    return (
        store.save(RUN_ID, STORY, "requirements", [REQUIREMENT]),
        store.save(RUN_ID, STORY, "scenarios", [SCENARIO]),
        store.save(RUN_ID, STORY, "test_cases", [CASE]),
    )


def test_loads_typed_checksum_verified_inputs(tmp_path):
    store = AutomationArtifactStore(tmp_path / "inputs.db")
    references = _references(store)
    bundle = load_automation_inputs(store, *references)
    assert bundle["requirements"] == [REQUIREMENT]
    assert bundle["test_cases"] == [CASE]
    assert len({ref.artifact_id for ref in references}) == 3
    assert all(len(ref.sha256) == 64 for ref in references)


def test_rejects_tampered_content_and_reference(tmp_path):
    store = AutomationArtifactStore(tmp_path / "inputs.db")
    ref = store.save(RUN_ID, STORY, "requirements", [REQUIREMENT])
    with pytest.raises(ValueError, match="checksum"):
        store.load(ref.model_copy(update={"sha256": "0" * 64}))
    with sqlite3.connect(store.path) as connection:
        connection.execute("UPDATE automation_inputs SET content = '[]' WHERE artifact_id = ?", (ref.artifact_id,))
    with pytest.raises(ValueError, match="checksum"):
        store.load(ref)


def test_rejects_metadata_and_schema_mismatch(tmp_path):
    store = AutomationArtifactStore(tmp_path / "inputs.db")
    ref = store.save(RUN_ID, STORY, "requirements", [REQUIREMENT])
    with pytest.raises(ValueError, match="metadata"):
        store.load(ref.model_copy(update={"story_id": "KEY-2"}))
    with pytest.raises(ValueError):
        store.save(RUN_ID, STORY, "requirements", [{"id": "KEY-1-AC-001"}])
    with pytest.raises(ValueError, match="different story"):
        store.save(RUN_ID, STORY, "requirements", [{**REQUIREMENT, "id": "KEY-2-AC-001"}])
    with pytest.raises(ValueError, match="duplicate"):
        store.save(RUN_ID, STORY, "requirements", [REQUIREMENT, REQUIREMENT])


def test_loads_broken_traceability_for_per_case_screening_and_rejects_wrong_bundle(tmp_path):
    store = AutomationArtifactStore(tmp_path / "inputs.db")
    req, scenario, case = _references(store)
    bad_case = store.save(RUN_ID, STORY, "test_cases", [{**CASE, "scenario_id": "KEY-1-TS-OTHER"}])
    assert load_automation_inputs(store, req, scenario, bad_case)["test_cases"][0]["scenario_id"] == "KEY-1-TS-OTHER"
    bad_scenario = store.save(
        RUN_ID, STORY, "scenarios", [{**SCENARIO, "requirement_ids": ["KEY-1-AC-999"]}]
    )
    assert load_automation_inputs(store, req, bad_scenario, case)["scenarios"][0]["requirement_ids"] == ["KEY-1-AC-999"]
    with pytest.raises(ValueError, match="artifact types"):
        load_automation_inputs(store, case, scenario, req)
