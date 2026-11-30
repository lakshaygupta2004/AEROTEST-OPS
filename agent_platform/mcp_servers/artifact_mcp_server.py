from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Literal

from agent_platform.guardrails.input_validation import validate_run_id
from agent_platform.services.automation_artifacts import (
    ArtifactReference,
    AutomationArtifactStore,
    load_automation_inputs,
)

try:
    from fastmcp import FastMCP
except Exception:  # pragma: no cover
    class FastMCP:  # type: ignore[override]
        def __init__(self, name: str):
            self.name = name

        def tool(self, *args, **kwargs):
            def decorator(func):
                return func
            return decorator


ROOT = Path(__file__).resolve().parents[2]
DB_PATH = ROOT / "agent_platform" / "data" / "artifacts.db"
RUNS_ROOT = ROOT / "runs"
DB_PATH.parent.mkdir(parents=True, exist_ok=True)

mcp = FastMCP("Artifact MCP")


def _get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


@mcp.tool()
def save_automation_input(
    run_id: str,
    story_id: str,
    artifact_type: Literal["requirements", "scenarios", "test_cases"],
    content: str,
) -> str:
    run_id = validate_run_id(run_id)
    run_dir = RUNS_ROOT / run_id
    if not run_dir.is_dir():
        raise ValueError("Run directory does not exist.")
    if (run_dir / "run.json").exists():
        raise ValueError("Completed run artifacts are immutable; create a new run.")
    items = json.loads(content)
    reference = AutomationArtifactStore(run_dir / "agent4" / "upstream-artifacts.sqlite3").save(
        run_id, story_id, artifact_type, items
    )
    return reference.model_dump_json()


@mcp.tool()
def load_automation_input_bundle(
    requirements_reference: str, scenarios_reference: str, cases_reference: str
) -> str:
    """Load integrity-checked inputs. Traceability must be screened for each case."""
    references = [
        ArtifactReference.model_validate_json(value)
        for value in (requirements_reference, scenarios_reference, cases_reference)
    ]
    run_id = validate_run_id(references[0].run_id)
    if any(reference.run_id != run_id for reference in references):
        raise ValueError("Automation artifacts must belong to the same run.")
    db_path = RUNS_ROOT / run_id / "agent4" / "upstream-artifacts.sqlite3"
    if not db_path.is_file():
        raise ValueError("Automation artifact store not found.")
    bundle = load_automation_inputs(AutomationArtifactStore(db_path), *references)
    return json.dumps(bundle, ensure_ascii=False)


@mcp.tool()
def save_artifact(run_id: str, stage: str, artifact_type: str, content: str) -> str:
    conn = _get_connection()
    try:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS artifacts (artifact_id TEXT PRIMARY KEY, run_id TEXT, stage TEXT, artifact_type TEXT, content TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP)",
        )
        existing = conn.execute(
            "SELECT artifact_id FROM artifacts "
            "WHERE run_id = ? AND stage = ? AND artifact_type = ? AND content = ? "
            "ORDER BY created_at LIMIT 1",
            (run_id, stage, artifact_type, content),
        ).fetchone()
        if existing is not None:
            return json.dumps({
                "artifact_id": existing[0],
                "run_id": run_id,
                "stage": stage,
                "artifact_type": artifact_type,
            })
        artifact_id = f"ART-{len(conn.execute('SELECT artifact_id FROM artifacts').fetchall()) + 1:05d}"
        conn.execute(
            "INSERT INTO artifacts (artifact_id, run_id, stage, artifact_type, content) VALUES (?, ?, ?, ?, ?)",
            (artifact_id, run_id, stage, artifact_type, content),
        )
        conn.commit()
        return json.dumps({"artifact_id": artifact_id, "run_id": run_id, "stage": stage, "artifact_type": artifact_type})
    finally:
        conn.close()


@mcp.tool()
def get_artifact(run_id: str, artifact_id: str) -> str:
    conn = _get_connection()
    try:
        row = conn.execute(
            "SELECT content FROM artifacts WHERE run_id = ? AND artifact_id = ?",
            (run_id, artifact_id),
        ).fetchone()
        if row is None:
            return json.dumps({"error": "artifact not found"})
        return row[0]
    finally:
        conn.close()


@mcp.tool()
def run_quality_gate(run_id: str, stage: str, findings: str) -> str:
    parsed = json.loads(findings)
    if not isinstance(parsed, list):
        raise ValueError("findings must be a JSON array")
    counts = {"CRITICAL": 0, "MAJOR": 0}
    for finding in parsed:
        if not isinstance(finding, dict):
            raise ValueError("each finding must be an object")
        severity = finding.get("severity")
        if severity not in counts:
            raise ValueError(f"unsupported finding severity: {severity!r}")
        if not isinstance(finding.get("code"), str) or not finding["code"].strip():
            raise ValueError("each finding must have a nonempty code")
        counts[severity] += 1
    decision = "BLOCK" if counts["CRITICAL"] else (
        "NEEDS_REWORK" if counts["MAJOR"] >= 3 else "PASS"
    )
    return json.dumps({
        "status": "NOT_ASSESSED", "provisional_decision": decision,
        "reason": "A verified independent static scan is not yet available.",
        "run_id": run_id, "stage": stage, "counts": counts, "findings": parsed,
    })


@mcp.tool()
def write_audit_log(action: str, actor: str, run_id: str, artifact_id: str, outcome: str, detail: str) -> str:
    return json.dumps({"action": action, "actor": actor, "run_id": run_id, "artifact_id": artifact_id, "outcome": outcome, "detail": detail})


if __name__ == "__main__":
    print("Artifact MCP server stub is ready.")
