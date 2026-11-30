from __future__ import annotations

from typing import Any


def validate_artifact_schema(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    required = {"run_id", "stage", "artifact_type"}
    return required.issubset(data.keys())
