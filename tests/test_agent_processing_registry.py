from concurrent.futures import ThreadPoolExecutor
import hashlib
from pathlib import Path

import pytest

from agent_platform.services.agent_processing_registry import (
    AgentProcessingRegistry,
    canonical_sha256,
    dependency_sha256,
)


def _registry(tmp_path: Path) -> AgentProcessingRegistry:
    return AgentProcessingRegistry(tmp_path / "registry.sqlite3")


def _record(registry, artifact, **overrides):
    values = {
        "story_id": "DEMO-1",
        "agent_name": "requirements",
        "agent_version": "1.2",
        "configuration": {"temperature": 0, "model": "stable"},
        "input_payload": {"story": "Search flights", "criteria": ["origin", "date"]},
        "dependencies": {"source": {"revision": "abc123"}},
        "status": "COMPLETED",
        "validation_passed": True,
        "artifact_path": artifact,
        "provenance": {"run_id": "RUN-20261119-110001", "validator": "quality-gate"},
    }
    values.update(overrides)
    return registry.record(**values)


def _lookup(registry, **overrides):
    values = {
        "story_id": "DEMO-1",
        "agent_name": "requirements",
        "agent_version": "1.2",
        "configuration": {"model": "stable", "temperature": 0},
        "input_payload": {"criteria": ["origin", "date"], "story": "Search flights"},
        "dependencies": {"source": {"revision": "abc123"}},
    }
    values.update(overrides)
    return registry.get_reusable(**values)


def test_canonical_hashes_ignore_mapping_order():
    assert canonical_sha256({"b": [2, 3], "a": 1}) == canonical_sha256(
        {"a": 1, "b": [2, 3]}
    )
    assert dependency_sha256({"z": {"revision": 2}, "a": {"revision": 1}}) == (
        dependency_sha256({"a": {"revision": 1}, "z": {"revision": 2}})
    )
    assert dependency_sha256({"source": "one"}) != dependency_sha256(
        {"source": "two"}
    )


def test_reuses_only_exact_validated_artifact_and_survives_reopen(tmp_path):
    artifact = tmp_path / "agent-output.json"
    artifact.write_text('{"cases":[1,2]}', encoding="utf-8")
    registry = _registry(tmp_path)
    record = _record(registry, artifact)

    assert record.artifact_sha256 == hashlib.sha256(artifact.read_bytes()).hexdigest()
    assert _lookup(registry) == record
    assert _lookup(_registry(tmp_path)).provenance == {
        "run_id": "RUN-20261119-110001",
        "validator": "quality-gate",
    }
    assert _lookup(registry, input_payload={"story": "changed"}) is None
    assert _lookup(registry, dependencies={"source": {"revision": "changed"}}) is None
    assert _lookup(registry, configuration={"model": "stable", "temperature": 0.1}) is None
    assert _lookup(registry, agent_version="2.0") is None
    assert _lookup(registry, agent_name="scenarios") is None


@pytest.mark.parametrize(
    ("status", "passed"),
    [("FAILED", False), ("INCOMPLETE", False), ("STALE", False), ("COMPLETED", False)],
)
def test_nonvalidated_or_noncompleted_attempt_is_not_reusable(tmp_path, status, passed):
    artifact = tmp_path / "output.json"
    artifact.write_text("artifact", encoding="utf-8")
    registry = _registry(tmp_path)
    _record(registry, artifact, status=status, validation_passed=passed)

    assert _lookup(registry) is None


def test_missing_or_tampered_artifacts_are_not_reused(tmp_path):
    artifact = tmp_path / "output.json"
    artifact.write_text("original", encoding="utf-8")
    registry = _registry(tmp_path)
    _record(registry, artifact)

    artifact.write_text("tampered", encoding="utf-8")
    assert _lookup(registry) is None

    artifact.unlink()
    assert _lookup(registry) is None


def test_latest_failed_attempt_blocks_an_older_cache_hit(tmp_path):
    artifact = tmp_path / "output.json"
    artifact.write_text("validated", encoding="utf-8")
    registry = _registry(tmp_path)
    original = _record(registry, artifact)

    failed = _record(
        registry,
        tmp_path / "missing-output.json",
        status="FAILED",
        validation_passed=False,
    )

    assert failed.created_at == original.created_at
    assert _lookup(registry) is None


def test_completed_record_requires_an_existing_file_and_validation_type_is_explicit(
    tmp_path,
):
    registry = _registry(tmp_path)
    with pytest.raises(ValueError, match="must exist"):
        _record(registry, tmp_path / "missing.json")
    artifact = tmp_path / "output.json"
    artifact.write_text("artifact", encoding="utf-8")
    with pytest.raises(TypeError, match="explicitly"):
        _record(registry, artifact, validation_passed=None)


def test_concurrent_registry_updates_remain_readable(tmp_path):
    registry = _registry(tmp_path)
    artifacts = []
    for index in range(8):
        artifact = tmp_path / f"output-{index}.json"
        artifact.write_text(f"artifact-{index}", encoding="utf-8")
        artifacts.append((index, artifact))

    def save(item):
        index, artifact = item
        return _record(
            registry,
            artifact,
            agent_name=f"agent-{index}",
            provenance={"writer": index},
        )

    with ThreadPoolExecutor(max_workers=8) as executor:
        records = list(executor.map(save, artifacts))

    assert len(records) == 8
    for record in records:
        assert _lookup(registry, agent_name=record.agent_name) == record
