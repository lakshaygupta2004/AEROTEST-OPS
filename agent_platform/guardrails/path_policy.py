from __future__ import annotations

from pathlib import Path

PROTECTED_SEGMENTS = {".git", ".idea", "target", "test-output", "__pycache__", "browser profiles", "logs"}


def ensure_safe_path(candidate: str | Path, *, root: str | Path | None = None) -> Path:
    path = Path(candidate)
    if path.is_absolute():
        raise ValueError(f"Absolute paths are not allowed: {candidate}")
    if ".." in path.parts:
        raise ValueError(f"Path traversal is not allowed: {candidate}")
    if any(part in PROTECTED_SEGMENTS for part in path.parts):
        raise ValueError(f"Protected path segment detected: {candidate}")
    if root is not None:
        root_path = Path(root).resolve()
        resolved = (root_path / path).resolve()
        if root_path not in resolved.parents and resolved != root_path:
            raise ValueError(f"Candidate escapes root: {candidate}")
        return resolved
    return path.resolve()
