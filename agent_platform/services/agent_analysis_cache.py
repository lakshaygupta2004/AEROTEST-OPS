"""Validated per-agent cache for Jira-backed design analysis."""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from agent_platform.services.agent_processing_registry import (
    AgentProcessingRegistry,
)

ArtifactValidator = Callable[[Any], None]


class AgentAnalysisCache:
    """Cache completed agent outputs while keeping cache files outside run folders."""

    def __init__(
        self,
        registry: AgentProcessingRegistry,
        artifact_root: str | Path,
        *,
        story_id: str,
        run_id: str,
        input_payload: Mapping[str, Any],
        configurations: Mapping[str, Mapping[str, Any]],
    ) -> None:
        self.registry = registry
        self.artifact_root = Path(artifact_root).resolve()
        self.story_id = story_id
        self.run_id = run_id
        self.input_payload = dict(input_payload)
        self.configurations = {
            agent: dict(configuration)
            for agent, configuration in configurations.items()
        }
        self._reused: list[str] = []
        self._generated: list[str] = []

    def _arguments(
        self, agent_name: str, dependencies: Mapping[str, Any]
    ) -> dict[str, Any]:
        configuration = self.configurations[agent_name]
        return {
            "story_id": self.story_id,
            "agent_name": agent_name,
            "agent_version": str(configuration["agent_version"]),
            "configuration": configuration,
            "input_payload": self.input_payload,
            "dependencies": dependencies,
        }

    def load(
        self,
        agent_name: str,
        dependencies: Mapping[str, Any],
        validate: ArtifactValidator,
    ) -> dict[str, Any] | None:
        """Return a parsed, schema-checked hit; invalidate all other outcomes."""
        arguments = self._arguments(agent_name, dependencies)
        try:
            record = self.registry.get_reusable(**arguments)
            if record is not None:
                payload = json.loads(Path(record.artifact_path).read_text(encoding="utf-8"))
                if not isinstance(payload, dict):
                    raise ValueError("Cached agent artifact must be a JSON object.")
                validate(payload)
                self._reused.append(agent_name)
                return payload
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, ValueError, TypeError):
            pass

        self.registry.record(
            **arguments,
            status="STALE",
            validation_passed=False,
            provenance={"run_id": self.run_id, "reason": "cache_miss_or_invalid_artifact"},
        )
        self._generated.append(agent_name)
        return None

    def save(
        self,
        agent_name: str,
        dependencies: Mapping[str, Any],
        payload: dict[str, Any],
        validate: ArtifactValidator,
    ) -> None:
        """Validate and atomically publish a new immutable cache artifact."""
        arguments = self._arguments(agent_name, dependencies)
        try:
            validate(payload)
            encoded = json.dumps(
                payload,
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
                allow_nan=False,
            ).encode("utf-8")
            directory = self.artifact_root / self.story_id
            directory.mkdir(parents=True, exist_ok=True)
            artifact = directory / f"{uuid.uuid4().hex}.json"
            pending = directory / f".{uuid.uuid4().hex}.pending"
            try:
                with pending.open("xb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(pending, artifact)
            finally:
                pending.unlink(missing_ok=True)
            self.registry.record(
                **arguments,
                status="COMPLETED",
                validation_passed=True,
                artifact_path=artifact,
                provenance={"run_id": self.run_id},
            )
        except Exception:
            self.registry.record(
                **arguments,
                status="FAILED",
                validation_passed=False,
                provenance={"run_id": self.run_id, "reason": "generation_or_validation_failed"},
            )
            raise

    def fail(self, agent_name: str, dependencies: Mapping[str, Any]) -> None:
        """Persist a failed generation attempt so it cannot be considered reusable."""
        self.registry.record(
            **self._arguments(agent_name, dependencies),
            status="FAILED",
            validation_passed=False,
            provenance={"run_id": self.run_id, "reason": "agent_generation_failed"},
        )

    def processing_record(self) -> dict[str, Any]:
        """Describe only the design-analysis agents managed by this cache."""
        return {
            "status": "COMPLETED",
            "reused_agents": list(self._reused),
            "generated_agents": list(self._generated),
        }
