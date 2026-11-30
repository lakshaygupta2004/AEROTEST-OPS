from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from agent_platform.guardrails.input_validation import (
    validate_artifact_id,
    validate_run_id,
    validate_story_id,
)
from agent_platform.models import CaseRecord, Requirement, Scenario


ArtifactKind = Literal["requirements", "scenarios", "test_cases"]
_MODELS = {
    "requirements": Requirement,
    "scenarios": Scenario,
    "test_cases": CaseRecord,
}


class ArtifactReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    artifact_id: str
    run_id: str
    story_id: str
    kind: ArtifactKind
    schema_version: Literal["1.0"]
    sha256: str
    created_at: str


class AutomationArtifactStore:
    """Run-scoped, structurally validated artifacts; hashes do not assert semantic correctness."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.execute(
            """CREATE TABLE IF NOT EXISTS automation_inputs (
                artifact_id TEXT PRIMARY KEY, run_id TEXT NOT NULL, story_id TEXT NOT NULL,
                kind TEXT NOT NULL, schema_version TEXT NOT NULL, sha256 TEXT NOT NULL,
                content TEXT NOT NULL, created_at TEXT NOT NULL
                    DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
            )"""
        )
        return connection

    @staticmethod
    def _validate_items(story_id: str, kind: ArtifactKind, items: list[dict[str, Any]]) -> None:
        if not isinstance(items, list):
            raise ValueError("Artifact items must be a list.")
        seen: set[str] = set()
        for item in items:
            model = _MODELS[kind].model_validate(item)
            if not model.id.startswith(f"{story_id}-"):
                raise ValueError("Artifact item belongs to a different story.")
            if model.id in seen:
                raise ValueError("Artifact contains duplicate item IDs.")
            seen.add(model.id)

    def save(
        self, run_id: str, story_id: str, kind: ArtifactKind, items: list[dict[str, Any]]
    ) -> ArtifactReference:
        run_id = validate_run_id(run_id)
        story_id = validate_story_id(story_id)
        if kind not in _MODELS:
            raise ValueError("Unsupported automation artifact type.")
        self._validate_items(story_id, kind, items)
        content = json.dumps(items, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        artifact_id = f"ART-{uuid.uuid4().hex[:10].upper()}"
        with closing(self._connect()) as connection, connection:
            connection.execute(
                "INSERT INTO automation_inputs "
                "(artifact_id, run_id, story_id, kind, schema_version, sha256, content) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (artifact_id, run_id, story_id, kind, "1.0", digest, content),
            )
            created_at = connection.execute(
                "SELECT created_at FROM automation_inputs WHERE artifact_id = ?", (artifact_id,)
            ).fetchone()[0]
        return ArtifactReference(
            artifact_id=artifact_id, run_id=run_id, story_id=story_id, kind=kind,
            schema_version="1.0", sha256=digest, created_at=created_at,
        )

    def load(self, reference: ArtifactReference) -> list[dict[str, Any]]:
        validate_artifact_id(reference.artifact_id)
        validate_run_id(reference.run_id)
        validate_story_id(reference.story_id)
        if not self.path.is_file():
            raise ValueError("Automation artifact store not found.")
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            row = connection.execute(
                "SELECT run_id, story_id, kind, schema_version, sha256, content, created_at "
                "FROM automation_inputs WHERE artifact_id = ?",
                (reference.artifact_id,),
            ).fetchone()
        if row is None:
            raise ValueError("Automation artifact not found.")
        run_id, story_id, kind, version, stored_digest, content, created_at = row
        if (run_id, story_id, kind, version, created_at) != (
            reference.run_id, reference.story_id, reference.kind,
            reference.schema_version, reference.created_at,
        ):
            raise ValueError("Automation artifact metadata mismatch.")
        actual = hashlib.sha256(content.encode("utf-8")).hexdigest()
        if not hmac.compare_digest(actual, stored_digest) or not hmac.compare_digest(
            actual, reference.sha256
        ):
            raise ValueError("Automation artifact checksum mismatch.")
        items = json.loads(content)
        self._validate_items(story_id, reference.kind, items)
        return items


def load_automation_inputs(
    store: AutomationArtifactStore,
    requirements_ref: ArtifactReference,
    scenarios_ref: ArtifactReference,
    cases_ref: ArtifactReference,
) -> dict[str, list[dict[str, Any]]]:
    """Load checksum-verified records; screen per-case traceability before use."""
    references = (requirements_ref, scenarios_ref, cases_ref)
    if tuple(item.kind for item in references) != ("requirements", "scenarios", "test_cases"):
        raise ValueError("Automation inputs must contain the three expected artifact types.")
    if len({(item.run_id, item.story_id) for item in references}) != 1:
        raise ValueError("Automation artifacts must belong to the same run and story.")
    requirements, scenarios, cases = (store.load(item) for item in references)
    return {"requirements": requirements, "scenarios": scenarios, "test_cases": cases}
