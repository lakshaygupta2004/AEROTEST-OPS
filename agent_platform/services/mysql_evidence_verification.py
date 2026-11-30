"""Opt-in, local MySQL evidence verification using the installed MySQL JDBC driver.

No database access occurs on import. Call only with explicit authorization and a
real screenshot beneath project_root/runs/run_id. PASS means an independently
read record exactly matches the request; it does not certify the browser test.
The fixed table is created on authorized calls only. Existing records are never
updated or deleted. Retry the same run/dataset unchanged after uncertain failures.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path


TABLE = "aerotest_evidence_verification"
_FIELDS = (
    "verification_id", "execution_id", "run_id", "dataset", "browser",
    "status", "screenshot_path", "screenshot_sha256", "reviewer",
)
_ERRORS = {
    "CONFIGURATION": ("BLOCKED", "Local database configuration is unavailable or invalid."),
    "NONLOCAL": ("BLOCKED", "Only an explicitly configured loopback database is allowed."),
    "AUTHENTICATION": ("BLOCKED", "Configured database authentication failed."),
    "SCHEMA": ("BLOCKED", "Configured database schema is unavailable."),
    "DATABASE": ("FAILED", "Database verification failed; retry unchanged to check an uncertain write."),
    "CONFLICT": ("FAILED", "Stored evidence differs; the existing row was not overwritten."),
}


def _result(status: str, message: str, **details: object) -> dict:
    return {"status": status, "message": message, "table": TABLE, **details}


def _encode(value: str) -> str:
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


def _driver() -> Path | None:
    jar = Path.home() / ".m2" / "repository" / "com" / "mysql" / "mysql-connector-j" / "8.0.33" / "mysql-connector-j-8.0.33.jar"
    return jar if jar.is_file() else None


def verify_mysql_evidence(
    project_root: Path, *, run_id: str, dataset: str, browser: str,
    status: str, screenshot_path: str, authorized: bool, reviewer: str,
) -> dict:
    """Return PASS/BLOCKED/FAILED without disclosing configuration or exceptions.

    PASS includes verification_id, record, created_at and disposition (INSERTED
    or EXISTING). A changed retry returns FAILED rather than updating its row.
    Java 21+ and the locally cached mysql-connector-j 8.0.33 JAR are required.
    Password precedence: project .env MYSQL_PASSWORD, process MYSQL_PASSWORD,
    then config.properties database.password. No tooling is downloaded.
    """
    if authorized is not True:
        return _result("BLOCKED", "Explicit database-write authorization is required.")
    if not isinstance(run_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,99}", run_id):
        return _result("BLOCKED", "A safe run identifier is required.")
    for value, limit in ((dataset, 255), (browser, 30), (reviewer, 200)):
        if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
            return _result("BLOCKED", "Dataset, browser and reviewer must be valid bounded text.")
    if not isinstance(status, str) or status not in {"PASS", "FAIL", "FAILED", "BLOCKED", "SKIPPED", "ERROR"}:
        return _result("BLOCKED", "An explicit supported execution status is required.")
    try:
        root = Path(project_root).resolve(strict=True)
        run_root = (root / "runs" / run_id).resolve(strict=True)
        if run_root != root / "runs" / run_id:
            raise ValueError
        if not isinstance(screenshot_path, str) or not screenshot_path:
            raise ValueError
        image = Path(screenshot_path)
        image = (image if image.is_absolute() else root / image).resolve(strict=True)
        image.relative_to(run_root)
        if not image.is_file() or image.stat().st_size == 0:
            raise ValueError
        relative_image = image.relative_to(root).as_posix()
        if len(relative_image) > 1000:
            raise ValueError
        with image.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except (OSError, ValueError, TypeError):
        return _result("BLOCKED", "Screenshot must be a nonempty file inside the specified run directory.")
    identity = json.dumps([run_id, dataset], ensure_ascii=False, separators=(",", ":"))
    try:
        for value in (dataset, browser, reviewer, relative_image):
            value.encode("utf-8")
        verification_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
    except UnicodeError:
        return _result("BLOCKED", "Evidence fields must contain valid UTF-8 text.")
    expected = dict(zip(_FIELDS, (
        verification_id, run_id, run_id, dataset, browser, status,
        relative_image, digest, reviewer,
    )))
    java = shutil.which("java")
    jar = _driver()
    helper = Path(__file__).with_name("MysqlEvidenceVerification.java")
    if not java or jar is None or not helper.is_file():
        return _result("BLOCKED", "Installed Java and the cached MySQL JDBC helper/driver are required.", verification_id=verification_id)
    payload = "\n".join(_encode(value) for value in (str(root), *expected.values())) + "\n"
    try:
        completed = subprocess.run(
            [java, "--class-path", str(jar), str(helper)], input=payload,
            text=True, encoding="utf-8", capture_output=True, timeout=45,
            cwd=root, check=False,
        )
        lines = completed.stdout.splitlines()
        if completed.returncode != 0 or not lines:
            return _result("FAILED", "JDBC verification did not complete; retry unchanged.", verification_id=verification_id)
        if lines[0].startswith("ERROR\t"):
            code = lines[0].partition("\t")[2]
            result_status, message = _ERRORS.get(code, _ERRORS["DATABASE"])
            return _result(result_status, message, verification_id=verification_id)
        if lines[0] not in {"PASS\tINSERTED", "PASS\tEXISTING"} or len(lines) != len(_FIELDS) + 2:
            raise ValueError
        values = [base64.b64decode(line, validate=True).decode("utf-8") for line in lines[1:]]
        actual = dict(zip(_FIELDS, values[:-1]))
        with image.open("rb") as stream:
            current_digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != expected or current_digest != digest or not values[-1]:
            return _result("FAILED", "Evidence readback or screenshot hash did not match.", verification_id=verification_id)
        return _result(
            "PASS", "Evidence matched on an independent database read.",
            verification_id=verification_id, record=actual,
            created_at=values[-1], disposition=lines[0].partition("\t")[2],
        )
    except (OSError, ValueError, UnicodeError, subprocess.SubprocessError):
        return _result("FAILED", "Evidence verification could not be confirmed; retry unchanged.", verification_id=verification_id)
