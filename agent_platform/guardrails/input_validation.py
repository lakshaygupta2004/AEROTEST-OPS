import re

STORY_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]*-[1-9][0-9]*$")
PROJECT_KEY_PATTERN = re.compile(r"^[A-Z][A-Z0-9_]{0,9}$")
RUN_PATTERN = re.compile(r"^RUN-[0-9]{8}-[0-9]{6}$")
ARTIFACT_PATTERN = re.compile(r"^ART-[A-Z0-9]{5,10}$")


def validate_story_id(value: str) -> str:
    normalized = str(value or "").strip().upper()
    if not STORY_PATTERN.fullmatch(normalized):
        raise ValueError(f"Invalid story id: {value!r}")
    return normalized


def validate_project_key(value: str) -> str:
    normalized = str(value or "").strip().upper()
    if not PROJECT_KEY_PATTERN.fullmatch(normalized):
        raise ValueError(f"Invalid project key: {value!r}")
    return normalized


def validate_run_id(value: str) -> str:
    normalized = str(value or "").strip().upper()
    if not RUN_PATTERN.fullmatch(normalized):
        raise ValueError(f"Invalid run id: {value!r}")
    return normalized


def validate_artifact_id(value: str) -> str:
    normalized = str(value or "").strip().upper()
    if not ARTIFACT_PATTERN.fullmatch(normalized):
        raise ValueError(f"Invalid artifact id: {value!r}")
    return normalized
