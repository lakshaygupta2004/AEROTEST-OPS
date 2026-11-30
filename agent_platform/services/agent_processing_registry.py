"""Persistent content-addressed registry for validated agent artifacts."""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import sqlite3
from collections.abc import Mapping
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from agent_platform.guardrails.input_validation import validate_story_id

ProcessingStatus = Literal["COMPLETED", "FAILED", "INCOMPLETE", "STALE"]
_STATUSES = {"COMPLETED", "FAILED", "INCOMPLETE", "STALE"}


def _json_value(value: Any) -> Any:
    """Convert supported JSON values to plain containers and reject ambiguous data."""
    if isinstance(value, Mapping):
        if any(not isinstance(key, str) for key in value):
            raise TypeError("JSON object keys must be strings.")
        return {key: _json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if value is None or type(value) in (str, int, bool):
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise TypeError(f"Value is not canonical JSON data: {type(value).__name__}")


def _canonical_json(value: Any) -> str:
    return json.dumps(
        _json_value(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )


def canonical_sha256(value: Any) -> str:
    """Return the deterministic SHA-256 of a JSON-compatible value."""
    return hashlib.sha256(_canonical_json(value).encode("utf-8")).hexdigest()


def _dependency_hashes(dependencies: Mapping[str, Any]) -> dict[str, str]:
    if not isinstance(dependencies, Mapping):
        raise TypeError("Dependencies must be a mapping of names to JSON payloads.")
    if any(not isinstance(name, str) or not name.strip() for name in dependencies):
        raise ValueError("Dependency names must be non-empty strings.")
    return {name: canonical_sha256(dependencies[name]) for name in sorted(dependencies)}


def dependency_sha256(dependencies: Mapping[str, Any]) -> str:
    """Hash sorted dependency names and their canonical payload hashes."""
    return canonical_sha256(_dependency_hashes(dependencies))


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _nonempty(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string.")
    return value.strip()


@dataclass(frozen=True)
class ProcessingRecord:
    story_id: str
    agent_name: str
    agent_version: str
    configuration_sha256: str
    input_sha256: str
    dependency_sha256: str
    dependency_hashes: dict[str, str]
    artifact_path: str | None
    artifact_sha256: str | None
    status: ProcessingStatus
    validation_passed: bool
    created_at: str
    updated_at: str
    provenance: dict[str, Any]


class AgentProcessingRegistry:
    """SQLite-backed registry; registry writes never modify registered artifacts."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS agent_processing_registry (
                    story_id TEXT NOT NULL,
                    agent_name TEXT NOT NULL,
                    agent_version TEXT NOT NULL,
                    configuration_sha256 TEXT NOT NULL,
                    configuration_json TEXT NOT NULL,
                    input_sha256 TEXT NOT NULL,
                    dependency_sha256 TEXT NOT NULL,
                    dependency_hashes_json TEXT NOT NULL,
                    artifact_path TEXT,
                    artifact_sha256 TEXT,
                    status TEXT NOT NULL CHECK (
                        status IN ('COMPLETED', 'FAILED', 'INCOMPLETE', 'STALE')
                    ),
                    validation_passed INTEGER NOT NULL CHECK (
                        validation_passed IN (0, 1)
                    ),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    provenance_json TEXT NOT NULL,
                    PRIMARY KEY (
                        story_id, agent_name, agent_version, configuration_sha256
                    ),
                    CHECK (artifact_sha256 IS NULL OR artifact_path IS NOT NULL)
                )"""
            )
            connection.commit()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.execute("PRAGMA busy_timeout=30000")
        return connection

    @staticmethod
    def _identity(story_id: str, agent_name: str, agent_version: str) -> tuple[str, str, str]:
        return (
            validate_story_id(story_id),
            _nonempty(agent_name, "Agent name"),
            _nonempty(agent_version, "Agent version"),
        )

    def record(
        self,
        *,
        story_id: str,
        agent_name: str,
        agent_version: str,
        configuration: Any,
        input_payload: Any,
        dependencies: Mapping[str, Any],
        status: ProcessingStatus,
        validation_passed: bool,
        artifact_path: str | Path | None = None,
        provenance: Mapping[str, Any] | None = None,
    ) -> ProcessingRecord:
        """Record the latest attempt for this story/agent/version/configuration key."""
        story_id, agent_name, agent_version = self._identity(
            story_id, agent_name, agent_version
        )
        if status not in _STATUSES:
            raise ValueError(f"Unsupported processing status: {status!r}")
        if type(validation_passed) is not bool:
            raise TypeError("validation_passed must be explicitly set to True or False.")
        if validation_passed and status != "COMPLETED":
            raise ValueError("Validation can pass only for a completed artifact.")
        if provenance is not None and not isinstance(provenance, Mapping):
            raise TypeError("Provenance must be a mapping.")

        configuration_json = _canonical_json(configuration)
        configuration_hash = hashlib.sha256(configuration_json.encode("utf-8")).hexdigest()
        input_hash = canonical_sha256(input_payload)
        dependency_hashes = _dependency_hashes(dependencies)
        dependency_hashes_json = _canonical_json(dependency_hashes)
        dependencies_hash = hashlib.sha256(dependency_hashes_json.encode("utf-8")).hexdigest()
        provenance_value = dict(provenance or {})
        provenance_json = _canonical_json(provenance_value)

        stored_path: str | None = None
        artifact_hash: str | None = None
        if artifact_path is not None:
            candidate = Path(artifact_path).expanduser().resolve()
            stored_path = str(candidate)
            if candidate.is_file():
                artifact_hash = _file_sha256(candidate)
            elif status == "COMPLETED":
                raise ValueError("A completed artifact must exist and be a file.")
        if status == "COMPLETED" and (stored_path is None or artifact_hash is None):
            raise ValueError("A completed artifact requires an artifact path and checksum.")

        now = _timestamp()
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """INSERT INTO agent_processing_registry (
                    story_id, agent_name, agent_version, configuration_sha256,
                    configuration_json, input_sha256, dependency_sha256,
                    dependency_hashes_json, artifact_path, artifact_sha256,
                    status, validation_passed, created_at, updated_at, provenance_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (story_id, agent_name, agent_version, configuration_sha256)
                DO UPDATE SET
                    configuration_json=excluded.configuration_json,
                    input_sha256=excluded.input_sha256,
                    dependency_sha256=excluded.dependency_sha256,
                    dependency_hashes_json=excluded.dependency_hashes_json,
                    artifact_path=excluded.artifact_path,
                    artifact_sha256=excluded.artifact_sha256,
                    status=excluded.status,
                    validation_passed=excluded.validation_passed,
                    updated_at=excluded.updated_at,
                    provenance_json=excluded.provenance_json""",
                (
                    story_id,
                    agent_name,
                    agent_version,
                    configuration_hash,
                    configuration_json,
                    input_hash,
                    dependencies_hash,
                    dependency_hashes_json,
                    stored_path,
                    artifact_hash,
                    status,
                    int(validation_passed),
                    now,
                    now,
                    provenance_json,
                ),
            )
            created_at, updated_at = connection.execute(
                """SELECT created_at, updated_at FROM agent_processing_registry
                   WHERE story_id=? AND agent_name=? AND agent_version=?
                     AND configuration_sha256=?""",
                (story_id, agent_name, agent_version, configuration_hash),
            ).fetchone()
        return ProcessingRecord(
            story_id=story_id,
            agent_name=agent_name,
            agent_version=agent_version,
            configuration_sha256=configuration_hash,
            input_sha256=input_hash,
            dependency_sha256=dependencies_hash,
            dependency_hashes=dependency_hashes,
            artifact_path=stored_path,
            artifact_sha256=artifact_hash,
            status=status,
            validation_passed=validation_passed,
            created_at=created_at,
            updated_at=updated_at,
            provenance=provenance_value,
        )

    def get_reusable(
        self,
        *,
        story_id: str,
        agent_name: str,
        agent_version: str,
        configuration: Any,
        input_payload: Any,
        dependencies: Mapping[str, Any],
    ) -> ProcessingRecord | None:
        """Return a cache hit only for matching hashes and a verified passed artifact."""
        story_id, agent_name, agent_version = self._identity(
            story_id, agent_name, agent_version
        )
        configuration_json = _canonical_json(configuration)
        configuration_hash = hashlib.sha256(configuration_json.encode("utf-8")).hexdigest()
        input_hash = canonical_sha256(input_payload)
        dependency_hashes = _dependency_hashes(dependencies)
        dependency_hashes_json = _canonical_json(dependency_hashes)
        dependencies_hash = hashlib.sha256(dependency_hashes_json.encode("utf-8")).hexdigest()

        with closing(self._connect()) as connection:
            row = connection.execute(
                """SELECT configuration_json, input_sha256, dependency_sha256,
                          dependency_hashes_json, artifact_path, artifact_sha256,
                          status, validation_passed, created_at, updated_at, provenance_json
                   FROM agent_processing_registry
                   WHERE story_id=? AND agent_name=? AND agent_version=?
                     AND configuration_sha256=?""",
                (story_id, agent_name, agent_version, configuration_hash),
            ).fetchone()
        if row is None:
            return None

        (
            stored_configuration,
            stored_input_hash,
            stored_dependencies_hash,
            stored_dependency_hashes,
            artifact_path,
            artifact_hash,
            status,
            validation_passed,
            created_at,
            updated_at,
            provenance_json,
        ) = row
        if (
            stored_configuration != configuration_json
            or not hmac.compare_digest(stored_input_hash, input_hash)
            or not hmac.compare_digest(stored_dependencies_hash, dependencies_hash)
            or stored_dependency_hashes != dependency_hashes_json
            or status != "COMPLETED"
            or validation_passed != 1
            or not artifact_path
            or not artifact_hash
        ):
            return None
        path = Path(artifact_path)
        try:
            if not path.is_file() or not hmac.compare_digest(
                _file_sha256(path), artifact_hash
            ):
                return None
        except OSError:
            return None

        return ProcessingRecord(
            story_id=story_id,
            agent_name=agent_name,
            agent_version=agent_version,
            configuration_sha256=configuration_hash,
            input_sha256=input_hash,
            dependency_sha256=dependencies_hash,
            dependency_hashes=dependency_hashes,
            artifact_path=artifact_path,
            artifact_sha256=artifact_hash,
            status="COMPLETED",
            validation_passed=True,
            created_at=created_at,
            updated_at=updated_at,
            provenance=json.loads(provenance_json),
        )
