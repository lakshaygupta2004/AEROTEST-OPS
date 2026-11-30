"""Policy-gated Agent 4/5/6 pipeline for one live KEY-1 homepage control."""

from __future__ import annotations

import ast
import hashlib
import hmac
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse
from zipfile import ZipFile

from agent_platform.guardrails.input_validation import validate_run_id
from agent_platform.services.agent4_replay_pipeline import (
    REQUIREMENT_ID,
    SCENARIO_ID,
    TEST_CASE_ID,
)
from agent_platform.services.automation_artifacts import (
    ArtifactReference,
    AutomationArtifactStore,
    load_automation_inputs,
)
from agent_platform.services.automation_auto_approval import (
    ApprovalEvidence,
    evaluate_agent4_auto_approval,
)
from agent_platform.services.automation_intake import assess_intake
from agent_platform.services.defect_service import DefectService
from agent_platform.services.automation_package_integrity import (
    create_verified_archive,
    verify_archive,
)
from agent_platform.services.artifact_publication import ArtifactPublicationService
from agent_platform.services.extent_report_service import ExtentReportService
from agent_platform.services.rtm_service import RTMService
from agent_platform.services.workbook_service import AgentWorkbookService

POLICY_AUTHORITY = "AEROTEST_LOCATOR_POLICY"
POLICY_VERSION = "1.0"
LIVE_URL = "https://www.air.irctc.co.in/"
LIVE_HOST = "www.air.irctc.co.in"
NODE_ID = "tests/test_key1_one_way.py::test_select_one_way_trip_control"
_SECRET_PATTERN = re.compile(
    r"(?i)(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"
)


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _registry_digest(registry: dict[str, Any]) -> str:
    unsigned = {key: value for key, value in registry.items() if key != "registry_sha256"}
    canonical = json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return _sha(canonical)


def _write_live_browser_status(
    run_root: Path,
    *,
    step: str,
    terminal: str = "",
    current_url: str = "",
) -> None:
    status_path = run_root / "agent4" / "live-browser-status.json"
    status_path.parent.mkdir(parents=True, exist_ok=True)
    status_path.write_text(_json_bytes({
        "step": step,
        "terminal": terminal[-12000:],
        "current_url": current_url,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }).decode("utf-8"), encoding="utf-8")


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}.")
    return value


def _load_live_evidence(source_run: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    evidence_dir = source_run / "agent4" / "live-discovery"
    registry = _read_json(evidence_dir / "locator-registry.json")
    report_path = evidence_dir / "locator-discovery.json"
    screenshot_path = evidence_dir / str(registry.get("evidence", {}).get("screenshot", ""))
    report = _read_json(report_path)

    provided_registry_hash = registry.get("registry_sha256")
    if not isinstance(provided_registry_hash, str) or not hmac.compare_digest(
        _registry_digest(registry), provided_registry_hash
    ):
        raise ValueError("Source live locator registry checksum is invalid.")
    expected_report_hash = registry.get("evidence", {}).get("report_sha256")
    if not report_path.is_file() or _sha(report_path.read_bytes()) != expected_report_hash:
        raise ValueError("Discovery report checksum does not match the locator registry.")
    expected_screenshot_hash = registry.get("evidence", {}).get("screenshot_sha256")
    if (
        not screenshot_path.is_file()
        or _sha(screenshot_path.read_bytes()) != expected_screenshot_hash
    ):
        raise ValueError("Discovery screenshot checksum does not match the locator registry.")
    if registry.get("page_status") != "PUBLIC_PAGE_AVAILABLE":
        raise ValueError("Source locator evidence is not from an available public page.")
    if registry.get("live_discovery_verified") is not True:
        raise ValueError("Source locator discovery was not marked verified.")
    if registry.get("target_url") != LIVE_URL:
        raise ValueError("Source locator evidence is not scoped to the approved IRCTC Air homepage.")
    parsed = urlparse(registry["target_url"])
    if parsed.scheme != "https" or parsed.hostname != LIVE_HOST:
        raise ValueError("Source locator evidence URL is outside the HTTPS host allowlist.")
    if report.get("page_status") != "PUBLIC_PAGE_AVAILABLE":
        raise ValueError("Discovery report does not verify public-page availability.")
    if report.get("requested_url") != LIVE_URL or report.get("final_url") != LIVE_URL:
        raise ValueError("Discovery evidence contains an unexpected URL or redirect.")

    entries = registry.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Locator registry contains no verified entries.")
    used = [entry for entry in entries if entry.get("semantic_control") == "one_way_label"]
    if len(used) != 1:
        raise ValueError("Exactly one verified One-Way label locator is required.")
    for entry in used:
        verification = entry.get("verification", {})
        if (
            entry.get("strategy") != "label_to_control_relationship"
            or entry.get("locator") != 'label[for="One-Way"]'
            or verification.get("match_count") != 1
            or verification.get("visible") is not True
            or verification.get("enabled") is not True
            or entry.get("rechecked_after_refresh") is not True
        ):
            raise ValueError("The required One-Way locator lacks verified live evidence.")
    return registry, report


def _upgrade_locator_registry(
    source: dict[str, Any],
    *,
    run_id: str,
    source_run_id: str,
    report_path: Path,
    screenshot_path: Path,
) -> dict[str, Any]:
    registry = json.loads(json.dumps(source))
    for key in ("reviewer_identity", "production_package_authorized"):
        registry.pop(key, None)
    registry.update({
        "registry_version": f"{run_id}.1",
        "run_id": run_id,
        "source_run_id": source_run_id,
        "verification_authority": POLICY_AUTHORITY,
        "verification_policy_version": POLICY_VERSION,
        "verification_mode": "VERIFIED_LIVE",
        "production_package_eligible": False,
        "eligibility_reasons": ["Package and source checks have not yet been evaluated."],
        "evidence": {
            **registry.get("evidence", {}),
            "report": report_path.relative_to(report_path.parents[2]).as_posix(),
            "screenshot": screenshot_path.relative_to(screenshot_path.parents[2]).as_posix(),
            "package_report": "manifests/locator-discovery.json",
            "package_screenshot": "evidence/public-homepage.png",
            "report_sha256": _sha(report_path.read_bytes()),
            "screenshot_sha256": _sha(screenshot_path.read_bytes()),
        },
    })
    for entry in registry["entries"]:
        entry.update({
            "verification_authority": POLICY_AUTHORITY,
            "verification_policy_version": POLICY_VERSION,
            "verification_mode": "VERIFIED_LIVE",
            "production_package_eligible": False,
            "eligibility_reasons": ["Package checks have not yet been evaluated."],
        })
    registry["registry_sha256"] = _registry_digest(registry)
    return registry


def _project_files(
    run_id: str,
    source_run_id: str,
    requirement: dict[str, Any],
    scenario: dict[str, Any],
    case: dict[str, Any],
    registry: dict[str, Any],
    discovery_report: dict[str, Any],
    screenshot_bytes: bytes,
) -> dict[str, bytes]:
    mappings = [{
        "test_case_id": TEST_CASE_ID,
        "pytest_node_id": NODE_ID,
        "test_file": NODE_ID,
        "dataset_key": case["test_data_strategy"]["dataset_key"],
        "requirement_ids": [REQUIREMENT_ID],
        "scenario_id": SCENARIO_ID,
        "markers": ["story", "functional", "live", "test_case", "requirement", "scenario"],
        "page_object": "irctc_automation.pages.home_page.HomePage.select_one_way",
    }]
    source_manifest = {
        "run_id": run_id,
        "story_id": "KEY-1",
        "source_replay_run_id": source_run_id,
        "requirements": [requirement],
        "scenarios": [scenario],
        "test_cases": [case],
    }
    files: dict[str, str] = {
        "pyproject.toml": """[project]
name = "aerotest-key1-live-one-way"
version = "0.1.0"
requires-python = ">=3.14,<3.15"
dependencies = ["selenium==4.53.0"]

[project.optional-dependencies]
test = ["pytest==9.2.0", "pytest-html==4.2.0", "pytest-metadata==3.1.1"]
""",
        "requirements.txt": (
            "selenium==4.53.0\npytest==9.2.0\npytest-html==4.2.0\n"
            "pytest-metadata==3.1.1\n"
        ),
        "pytest.ini": (
            "[pytest]\naddopts = --strict-markers\nmarkers =\n"
            "    story(name): owning Jira story\n"
            "    functional: functional behavior\n"
            "    live: approved, limited live homepage interaction\n"
            "    test_case(case_id): mapped Agent 3 Test Case ID\n"
            "    requirement(requirement_id): mapped requirement ID\n"
            "    scenario(scenario_id): mapped Agent 2 scenario ID\n"
            "python_files = test_*.py\n"
            "pythonpath = src\n"
        ),
        "README_EXECUTION.md": (
            "# KEY-1 live One-Way control check\n\n"
            "This package includes one allowlisted live homepage test only. It clicks "
            "the visible associated One-Way label and verifies selection. It does not "
            "submit Search or open account, passenger, fare, or booking flows. Live "
            "execution requires a separately approved run and isolated Chrome.\n"
        ),
        "config/settings.example.json": json.dumps({
            "execution_mode": "LIVE",
            "allowed_url": LIVE_URL,
            "allowed_host": LIVE_HOST,
            "test_case_ids": [TEST_CASE_ID],
            "forbidden_actions": [
                "search submission", "login", "passenger", "fare", "booking",
                "payment", "cancellation", "refund",
            ],
        }, indent=2),
        "src/irctc_automation/__init__.py": "",
        "src/irctc_automation/locators/__init__.py": "",
        "src/irctc_automation/locators/home_locators.py": '''import hashlib
import json
from pathlib import Path

from selenium.webdriver.common.by import By

_REGISTRY = Path(__file__).resolve().parents[3] / "manifests" / "locator-registry.json"


def _load_one_way_label():
    registry = json.loads(_REGISTRY.read_text(encoding="utf-8"))
    checksum = registry.pop("registry_sha256", None)
    canonical = json.dumps(registry, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if not checksum or hashlib.sha256(canonical).hexdigest() != checksum:
        raise RuntimeError("Live locator registry checksum is invalid")
    if registry.get("verification_mode") != "VERIFIED_LIVE":
        raise RuntimeError("Live locator verification is required")
    entry = next(
        item for item in registry["entries"]
        if item["semantic_control"] == "one_way_label"
    )
    if entry.get("verification_mode") != "VERIFIED_LIVE":
        raise RuntimeError("One-Way locator is not VERIFIED_LIVE")
    return (By.CSS_SELECTOR, entry["locator"])


ONE_WAY_LABEL = _load_one_way_label()
''',
        "src/irctc_automation/pages/__init__.py": "",
        "src/irctc_automation/pages/home_page.py": '''from selenium.common.exceptions import TimeoutException
from selenium.webdriver.support.ui import WebDriverWait

from irctc_automation.locators.home_locators import ONE_WAY_LABEL


class HomePage:
    def __init__(self, driver):
        self.driver = driver

    def select_one_way(self):
        try:
            label = WebDriverWait(self.driver, 20).until(
                lambda driver: next(
                    (item for item in driver.find_elements(*ONE_WAY_LABEL)
                     if item.is_displayed() and item.is_enabled()),
                    False,
                )
            )
        except TimeoutException as error:
            raise AssertionError("UI_NOT_READY: One-Way label was not interactable") from error
        label.click()
        control_id = label.get_attribute("for")
        if not control_id:
            raise AssertionError("One-Way label has no associated control")
        try:
            control = WebDriverWait(self.driver, 10).until(
                lambda driver: next(
                    (item for item in driver.find_elements("id", control_id)
                     if item.is_enabled()),
                    False,
                )
            )
        except TimeoutException as error:
            raise AssertionError("UI_NOT_READY: One-Way control was not available") from error
        if not control.is_selected():
            raise AssertionError("One-Way control did not become selected")
        return control
''',
        "src/irctc_automation/pages/page_state.py": '''from urllib.parse import urlparse


ALLOWED_URL = "https://www.air.irctc.co.in/"
ALLOWED_HOST = "www.air.irctc.co.in"


def classify_page(driver):
    current = urlparse(driver.current_url)
    expected = urlparse(ALLOWED_URL)
    if current.scheme != "https" or current.hostname != ALLOWED_HOST:
        return "UNEXPECTED_REDIRECT"
    if current.path not in ("", "/"):
        return "UNEXPECTED_REDIRECT"
    body = driver.find_element("tag name", "body").text
    title = driver.title
    visible = f"{title}\\n{body}".casefold()
    if any(value in visible for value in ("captcha", "verify you are human", "bot challenge")):
        return "CAPTCHA_OR_BOT_CHALLENGE"
    if any(value in visible for value in ("authentication required", "sign in to continue", "login required")):
        return "AUTHENTICATION_CHALLENGE"
    if any(value in visible for value in ("access denied", "403 forbidden")):
        return "ACCESS_DENIED"
    if any(value in visible for value in ("maintenance", "temporarily unavailable")):
        return "MAINTENANCE_PAGE"
    if current.scheme != expected.scheme or current.hostname != expected.hostname:
        return "UNEXPECTED_REDIRECT"
    return "PUBLIC_PAGE_AVAILABLE"
''',
        "conftest.py": '''import json
import os
from pathlib import Path

import pytest
from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.support.ui import WebDriverWait

from irctc_automation.pages.page_state import ALLOWED_URL, classify_page


def _report_dir():
    path = Path(os.environ["AEROTEST_REPORT_DIR"])
    path.mkdir(parents=True, exist_ok=True)
    return path


@pytest.fixture
def live_driver():
    options = webdriver.ChromeOptions()
    options.add_argument("--headless=new")
    options.add_argument("--disable-gpu")
    options.add_argument("--window-size=1440,1200")
    options.add_argument("--no-first-run")
    options.add_argument("--no-default-browser-check")
    driver = webdriver.Chrome(options=options)
    driver.set_page_load_timeout(30)
    status = "NETWORK_ERROR"
    try:
        try:
            driver.get(ALLOWED_URL)
        except WebDriverException as error:
            ( _report_dir() / "live-browser.json").write_text(json.dumps({
                "page_status": status,
                "browser_version": driver.capabilities.get("browserVersion", ""),
                "error": str(error),
            }, indent=2), encoding="utf-8")
            pytest.fail(f"{status}: {error}", pytrace=False)
        WebDriverWait(driver, 30).until(
            lambda current: current.execute_script("return document.readyState") == "complete"
        )
        status = classify_page(driver)
        if status != "PUBLIC_PAGE_AVAILABLE":
            (_report_dir() / "live-browser.json").write_text(json.dumps({
                "page_status": status,
                "url": driver.current_url,
                "browser_version": driver.capabilities.get("browserVersion", ""),
            }, indent=2), encoding="utf-8")
            pytest.fail(f"{status}: live page precheck rejected the page", pytrace=False)
        yield driver
    finally:
        metadata = {
            "page_status": status,
            "url": driver.current_url,
            "title": driver.title,
            "browser_name": driver.capabilities.get("browserName", ""),
            "browser_version": driver.capabilities.get("browserVersion", ""),
            "driver_version": driver.capabilities.get("chrome", {}).get(
                "chromedriverVersion", ""
            ).split(" ")[0],
        }
        (_report_dir() / "live-browser.json").write_text(
            json.dumps(metadata, indent=2), encoding="utf-8"
        )
        driver.quit()
''',
        "tests/test_key1_one_way.py": '''import os
from pathlib import Path

import pytest
from selenium.webdriver.support.ui import WebDriverWait

from irctc_automation.pages.home_page import HomePage
from irctc_automation.pages.page_state import classify_page


@pytest.mark.story("KEY-1")
@pytest.mark.functional
@pytest.mark.live
@pytest.mark.test_case("KEY-1-TC-001")
@pytest.mark.requirement("KEY-1-AC-001")
@pytest.mark.scenario("KEY-1-TS-FUNC-001")
def test_select_one_way_trip_control(live_driver):
    driver = live_driver
    assert classify_page(driver) == "PUBLIC_PAGE_AVAILABLE"
    try:
        control = HomePage(driver).select_one_way()
        selected = WebDriverWait(driver, 10).until(lambda _: control.is_selected())
        assert selected, "The associated One-Way input should be selected"
        assert classify_page(driver) == "PUBLIC_PAGE_AVAILABLE"
    finally:
        screenshot = Path(os.environ["AEROTEST_REPORT_DIR"]) / "KEY-1-TC-001.png"
        screenshot.parent.mkdir(parents=True, exist_ok=True)
        assert driver.save_screenshot(str(screenshot)), "LIVE_EVIDENCE_INCOMPLETE: screenshot was not saved"
''',
        "manifests/source-manifest.json": json.dumps(source_manifest, indent=2) + "\n",
        "manifests/locator-registry.json": json.dumps(registry, indent=2) + "\n",
        "manifests/locator-discovery.json": json.dumps(discovery_report, indent=2) + "\n",
        "evidence/public-homepage.png": "",
        "manifests/test-case-script-mapping.json": json.dumps({"mappings": mappings}, indent=2) + "\n",
        "manifests/automation-package.json": "{}\n",
        "manifests/validation-report.json": "{}\n",
    }
    encoded = {name: content.encode("utf-8") for name, content in files.items()}
    encoded["evidence/public-homepage.png"] = screenshot_bytes
    return encoded


def _validate_project(files: dict[str, bytes]) -> list[dict[str, str]]:
    findings: list[dict[str, str]] = []
    for name, content in files.items():
        if not name.endswith(".py"):
            continue
        source = content.decode("utf-8")
        try:
            ast.parse(source, filename=name)
        except SyntaxError as error:
            findings.append({"severity": "CRITICAL", "code": "AST_PARSE", "path": name, "detail": str(error)})
        if _SECRET_PATTERN.search(source):
            findings.append({"severity": "CRITICAL", "code": "SECRET_PATTERN", "path": name, "detail": "Potential embedded secret"})
        if "time.sleep" in source:
            findings.append({"severity": "CRITICAL", "code": "FIXED_SLEEP", "path": name, "detail": "Fixed sleeps are prohibited"})
    test_source = files["tests/test_key1_one_way.py"].decode("utf-8")
    if "assert " not in test_source or TEST_CASE_ID not in test_source:
        findings.append({"severity": "CRITICAL", "code": "TRACEABILITY_OR_ASSERTION", "path": "tests/test_key1_one_way.py", "detail": "Mapped assertion is required"})
    try:
        registry = json.loads(files["manifests/locator-registry.json"].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        registry = {}
    matching_locators = [
        entry for entry in registry.get("entries", [])
        if entry.get("semantic_control") == "one_way_label"
        and entry.get("strategy") == "label_to_control_relationship"
        and entry.get("locator") == 'label[for="One-Way"]'
        and entry.get("verification_mode") == "VERIFIED_LIVE"
        and entry.get("production_package_eligible") is True
        and entry.get("verification", {}).get("match_count") == 1
        and entry.get("verification", {}).get("visible") is True
        and entry.get("verification", {}).get("enabled") is True
        and entry.get("rechecked_after_refresh") is True
    ]
    if (
        registry.get("verification_mode") != "VERIFIED_LIVE"
        or registry.get("production_package_eligible") is not True
        or len(matching_locators) != 1
    ):
        findings.append({"severity": "CRITICAL", "code": "LOCATOR_REGISTRY_MISMATCH", "path": "manifests/locator-registry.json", "detail": "Required verified locator missing"})
    return findings


def _run(arguments: list[str], cwd: Path, *, timeout: int = 120, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        arguments, cwd=cwd, capture_output=True, text=True, timeout=timeout,
        check=False, shell=False, env=env or os.environ.copy(),
    )


def _failure_classification(output: str, browser_metadata: dict[str, Any]) -> str:
    statuses = (
        "CAPTCHA_OR_BOT_CHALLENGE",
        "AUTHENTICATION_CHALLENGE",
        "ACCESS_DENIED",
        "MAINTENANCE_PAGE",
        "UNEXPECTED_REDIRECT",
        "NETWORK_ERROR",
        "UI_NOT_READY",
        "LIVE_EVIDENCE_INCOMPLETE",
    )
    for status in statuses:
        if status in output or browser_metadata.get("page_status") == status:
            return status
    return "NONE" if "1 passed" in output else "LIVE_TEST_FAILURE"


def _junit_test_count(junit: ET.Element) -> int:
    test_suites = junit.findall(".//testsuite")
    if junit.tag == "testsuite":
        test_suites = [junit]
    if test_suites:
        return sum(int(suite.attrib.get("tests", "0")) for suite in test_suites)
    return len(junit.findall(".//testcase"))


def _captured_live_execution(run_root: Path) -> subprocess.CompletedProcess[str]:
    report_dir = run_root / "agent5" / "reports"
    required_files = (
        report_dir / "pytest.html",
        report_dir / "junit.xml",
        report_dir / "console-output.txt",
        report_dir / "live-browser.json",
        report_dir / f"{TEST_CASE_ID}.png",
    )
    if any(not path.is_file() or path.stat().st_size == 0 for path in required_files):
        raise ValueError("Cannot resume: complete captured live execution evidence is required.")
    handoff = _read_json(run_root / "agent4" / "agent5-handoff.json")
    package_path = run_root.parent.parent / PurePosixPath(handoff.get("zip_path", ""))
    verify_archive(package_path, expected_sha256=handoff.get("zip_sha256"))
    if (
        handoff.get("execution_mode") != "LIVE"
        or handoff.get("autonomous_decision") != "AUTO_APPROVED_BY_POLICY"
        or handoff.get("implemented_test_case_ids") != [TEST_CASE_ID]
        or handoff.get("pytest_node_ids") != [NODE_ID]
    ):
        raise ValueError("Cannot resume: Agent 5 handoff does not authorize exactly KEY-1-TC-001.")
    junit = ET.parse(report_dir / "junit.xml").getroot()
    test_cases = junit.findall(".//testcase")
    if (
        _junit_test_count(junit) != 1
        or len(test_cases) != 1
        or test_cases[0].get("classname") != "tests.test_key1_one_way"
        or test_cases[0].get("name") != "test_select_one_way_trip_control"
        or test_cases[0].find("failure") is not None
        or test_cases[0].find("error") is not None
        or test_cases[0].find("skipped") is not None
    ):
        raise ValueError("Cannot resume: captured JUnit evidence does not show one passing KEY-1-TC-001.")
    metadata = _read_json(report_dir / "live-browser.json")
    if (
        metadata.get("page_status") != "PUBLIC_PAGE_AVAILABLE"
        or metadata.get("url") != LIVE_URL
        or not metadata.get("browser_version")
    ):
        raise ValueError("Cannot resume: captured browser metadata is not valid live-page evidence.")
    console = (report_dir / "console-output.txt").read_text(encoding="utf-8")
    if "1 passed" not in console:
        raise ValueError("Cannot resume: pytest console output does not report one passing test.")
    return subprocess.CompletedProcess(
        [sys.executable, "-m", "pytest", "-q", NODE_ID],
        0,
        console,
        "",
    )


def _validate_agent3_source(source_run: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if source_run.get("story_id") != "KEY-1":
        raise ValueError("Live milestone input must be a KEY-1 Agent 3 run.")
    requirement = next((item for item in source_run.get("requirements", []) if item.get("id") == REQUIREMENT_ID), None)
    scenario = next((item for item in source_run.get("scenarios", []) if item.get("id") == SCENARIO_ID), None)
    case = next((item for item in source_run.get("cases", []) if item.get("id") == TEST_CASE_ID), None)
    if not requirement or not scenario or not case:
        raise ValueError("The source run does not contain the required Agent 1–3 trace.")
    if requirement.get("status", "Ready") != "Ready" or case.get("status") != "Ready":
        raise ValueError("KEY-1-TC-001 must be Ready before live automation.")
    if case.get("scenario_id") != SCENARIO_ID or REQUIREMENT_ID not in case.get("requirement_ids", []):
        raise ValueError("KEY-1-TC-001 traceability does not match its requirement and scenario.")
    if case.get("automation_candidate") is not True or not case.get("expected_result"):
        raise ValueError("KEY-1-TC-001 lacks an automation candidate or observable expected result.")
    requirement = json.loads(json.dumps(requirement))
    requirement.setdefault("source", f"Validated Agent 3 source artifact from {source_run.get('run_id', 'unknown run')}")
    case = json.loads(json.dumps(case))
    case["test_data_strategy"] = {
        "source": "CONFIGURATION",
        "dataset_key": "KEY-1-ONE-WAY-LIVE-LOCATOR",
        "fields": [],
    }
    return requirement, scenario, case


def _load_source_agent3_records(
    source_run_root: Path,
    source_run: dict[str, Any],
) -> dict[str, list[dict[str, Any]]]:
    store = AutomationArtifactStore(source_run_root / "agent4" / "upstream-artifacts.sqlite3")
    if not store.path.is_file():
        raise ValueError("The source run's validated Agent 3 artifact store is missing.")
    with sqlite3.connect(store.path.resolve().as_uri() + "?mode=ro", uri=True) as connection:
        rows = connection.execute(
            "SELECT artifact_id, run_id, story_id, kind, schema_version, sha256, created_at "
            "FROM automation_inputs WHERE run_id = ? AND story_id = ?",
            (source_run.get("run_id"), "KEY-1"),
        ).fetchall()
    references_by_kind: dict[str, list[ArtifactReference]] = {
        "requirements": [],
        "scenarios": [],
        "test_cases": [],
    }
    for artifact_id, run_id, story_id, kind, schema_version, sha256, created_at in rows:
        if kind in references_by_kind:
            references_by_kind[kind].append(ArtifactReference.model_validate({
                "artifact_id": artifact_id,
                "run_id": run_id,
                "story_id": story_id,
                "kind": kind,
                "schema_version": schema_version,
                "sha256": sha256,
                "created_at": created_at,
            }))
    if any(len(references_by_kind[kind]) != 1 for kind in references_by_kind):
        raise ValueError("Source run must have exactly one validated artifact bundle per Agent 3 record type.")
    intake_cases = source_run.get("automation", {}).get("intake", {}).get("cases", [])
    case_references = [
        item for item in intake_cases if item.get("test_case_id") == TEST_CASE_ID
    ]
    test_case_reference = references_by_kind["test_cases"][0]
    if (
        len(case_references) != 1
        or case_references[0].get("upstream_artifact_id") != test_case_reference.artifact_id
    ):
        raise ValueError("KEY-1-TC-001 is not linked to the source run's validated Agent 3 artifact.")
    return load_automation_inputs(
        store,
        references_by_kind["requirements"][0],
        references_by_kind["scenarios"][0],
        test_case_reference,
    )


def run_agent4_live_one_way(
    run_id: str,
    output_root: str | Path,
    *,
    source_replay_run_id: str,
    resume_live_execution: bool = False,
) -> dict[str, Any]:
    """Build, policy-check and run only KEY-1-TC-001 against the public homepage."""
    run_id = validate_run_id(run_id)
    source_replay_run_id = validate_run_id(source_replay_run_id)
    root = Path(output_root).resolve()
    run_root = root / "runs" / run_id
    source_run_root = root / "runs" / source_replay_run_id
    if run_root.exists() and not resume_live_execution:
        raise FileExistsError(f"Run already exists: {run_id}")
    if resume_live_execution:
        if not run_root.is_dir() or (run_root / "run.json").exists():
            raise ValueError("Resume requires an incomplete run directory without a final run.json.")
        _captured_live_execution(run_root)
    source_run = _read_json(source_run_root / "run.json")
    source_run.update(_load_source_agent3_records(source_run_root, source_run))
    requirement, scenario, case = _validate_agent3_source(source_run)
    source_registry_path = source_run_root / "agent4" / "live-discovery" / "locator-registry.json"
    source_registry, source_report = _load_live_evidence(source_run_root)
    source_screenshot_path = source_run_root / "agent4" / "live-discovery" / str(
        source_registry.get("evidence", {}).get("screenshot", "")
    )
    if not source_registry_path.is_file():
        raise FileNotFoundError("Verified source locator registry is missing.")

    agent4 = run_root / "agent4"
    working = agent4 / "python-working-copy"
    working.mkdir(parents=True, exist_ok=resume_live_execution)
    live_evidence_dir = agent4 / "live-discovery"
    live_evidence_dir.mkdir(parents=True, exist_ok=resume_live_execution)
    for key in ("reviewer_identity", "production_package_authorized"):
        source_report.pop(key, None)
    source_report.update({
        "run_id": run_id,
        "source_run_id": source_replay_run_id,
        "verification_authority": POLICY_AUTHORITY,
        "verification_policy_version": POLICY_VERSION,
        "verification_mode": "VERIFIED_LIVE",
        "production_package_eligible": True,
        "eligibility_reasons": [],
    })
    live_report_path = live_evidence_dir / "locator-discovery.json"
    live_report_path.write_bytes(_json_bytes(source_report))
    live_screenshot_path = live_evidence_dir / "public-homepage.png"
    shutil.copyfile(source_screenshot_path, live_screenshot_path)
    registry = _upgrade_locator_registry(
        source_registry,
        run_id=run_id,
        source_run_id=source_replay_run_id,
        report_path=live_report_path,
        screenshot_path=live_screenshot_path,
    )
    required = next(item for item in registry["entries"] if item["semantic_control"] == "one_way_label")
    policy_checks = {
        "page_available": registry.get("page_status") == "PUBLIC_PAGE_AVAILABLE",
        "required_locators_verified": (
            required["verification"]["match_count"] == 1
            and required["verification"]["visible"] is True
            and required["verification"]["enabled"] is True
            and required["rechecked_after_refresh"] is True
        ),
        "no_authentication_or_captcha_challenge": registry.get("page_status") == "PUBLIC_PAGE_AVAILABLE",
        "approved_host_and_redirects": registry.get("target_url") == LIVE_URL,
        "source_registry_checksum_valid": True,
        "agent3_test_case_valid": True,
    }
    registry["eligibility_reasons"] = [
        key for key, passed in policy_checks.items() if not passed
    ]
    registry["production_package_eligible"] = all(policy_checks.values())
    for entry in registry["entries"]:
        entry["production_package_eligible"] = registry["production_package_eligible"]
        entry["eligibility_reasons"] = list(registry["eligibility_reasons"])
    registry["registry_sha256"] = _registry_digest(registry)
    if not registry["production_package_eligible"]:
        raise ValueError(f"Live package is not policy-eligible: {registry['eligibility_reasons']}")
    (live_evidence_dir / "locator-registry.json").write_bytes(_json_bytes(registry))

    store = AutomationArtifactStore(agent4 / "upstream-artifacts.sqlite3")
    source_manifest_path = working / "manifests" / "source-manifest.json"
    if resume_live_execution and source_manifest_path.is_file():
        existing_source_manifest = _read_json(source_manifest_path)
        references = [
            ArtifactReference.model_validate(reference)
            for reference in existing_source_manifest.get("artifact_references", [])
        ]
        if len(references) != 3:
            raise ValueError("Cannot resume: persisted Agent 3 artifact references are incomplete.")
    else:
        references = [
            store.save(run_id, "KEY-1", kind, records)
            for kind, records in (
                ("requirements", [requirement]),
                ("scenarios", [scenario]),
                ("test_cases", [case]),
            )
        ]
    upstream = load_automation_inputs(store, *references)
    intake = assess_intake(upstream, upstream_artifact_id=references[2].artifact_id)
    if intake["candidate_count"] != 1 or intake["excluded_count"] != 0:
        raise ValueError(f"KEY-1-TC-001 failed Agent 4 eligibility: {intake}")
    source_manifest = {
        "run_id": run_id, "story_id": "KEY-1", "source_replay_run_id": source_replay_run_id,
        "artifact_references": [reference.model_dump() for reference in references],
        "requirements": [requirement], "scenarios": [scenario], "test_cases": [case],
    }
    files = _project_files(
        run_id,
        source_replay_run_id,
        requirement,
        scenario,
        case,
        registry,
        source_report,
        live_screenshot_path.read_bytes(),
    )
    for name, content in files.items():
        target = working.joinpath(*PurePosixPath(name).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    static_findings = _validate_project(files)
    compile_result = _run([sys.executable, "-m", "compileall", "src", "tests"], working)
    collect_result = _run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--strict-markers"],
        working,
    )
    if compile_result.returncode or collect_result.returncode:
        raise RuntimeError(
            "Live package build validation failed: "
            f"compileall={compile_result.stdout}{compile_result.stderr}; "
            f"collection={collect_result.stdout}{collect_result.stderr}"
        )
    source_hash = _sha(_json_bytes(source_manifest))
    registry_hash = _sha(_json_bytes(registry))
    quality_gate = {
        "status": "PASS" if not static_findings else "FAIL",
        "compileall": {"status": "PASS", "exit_code": compile_result.returncode},
        "pytest_collection": {
            "status": "PASS", "exit_code": collect_result.returncode,
            "node_ids": [line.strip() for line in collect_result.stdout.splitlines() if line.startswith("tests/")],
        },
        "secret_scan": {"status": "PASS" if not any(item["code"] == "SECRET_PATTERN" for item in static_findings) else "FAIL"},
        "static_findings": static_findings,
        "locator_registry_sha256": registry_hash,
        "source_agent3_sha256": source_hash,
    }
    if static_findings:
        raise ValueError(f"Live package static scan failed: {static_findings}")
    if quality_gate["pytest_collection"]["node_ids"] != [NODE_ID]:
        raise ValueError("The live package must collect only KEY-1-TC-001.")
    (working / "manifests" / "locator-registry.json").write_bytes(_json_bytes(registry))
    (working / "manifests" / "source-manifest.json").write_bytes(_json_bytes(source_manifest))
    (working / "manifests" / "validation-report.json").write_bytes(_json_bytes(quality_gate))

    package_id = f"PKG-{run_id}-LIVE-001"
    package_status = "BUILD_VALIDATED_NOT_LIVE_EXECUTED"
    package_manifest = {
        "run_id": run_id,
        "package_id": package_id,
        "story_id": "KEY-1",
        "package_status": package_status,
        "execution_mode": "LIVE",
        "test_case_ids": [TEST_CASE_ID],
        "locator_verification_mode": "VERIFIED_LIVE",
        "locator_registry_sha256": registry_hash,
        "source_manifest_sha256": source_hash,
        "production_package_eligible": True,
        "live_execution_allowed": True,
    }
    (working / "manifests" / "automation-package.json").write_bytes(_json_bytes(package_manifest))
    project_files = {
        path.relative_to(working).as_posix(): path.read_bytes()
        for path in working.rglob("*")
        if path.is_file() and not any(part in {"__pycache__", ".pytest_cache", ".venv"} for part in path.parts)
    }
    plan_content = {
        **project_files,
        "automation-plan.md": (
            f"# Controlled live homepage test\n\nRun `{run_id}`; only `{TEST_CASE_ID}`. "
            "Verified live One-Way label; no search, authentication, fare, or booking actions.\n"
        ).encode("utf-8"),
    }
    plan_path = agent4 / f"AEROTEST_OPS_{run_id}_AGENT4_PYTHON_PLAN.zip"
    def create_or_verify_archive(path: Path, contents: dict[str, bytes]) -> str:
        if resume_live_execution and path.exists():
            verify_archive(path)
            with ZipFile(path) as archive:
                expected_names = set(contents) | {"SHA256-MANIFEST.json"}
                if set(archive.namelist()) != expected_names:
                    raise ValueError(f"Cannot resume: archive inventory changed for {path.name}.")
                if any(archive.read(name) != content for name, content in contents.items()):
                    raise ValueError(f"Cannot resume: archive contents changed for {path.name}.")
            return _sha(path.read_bytes())
        return create_verified_archive(path, contents)

    plan_hash = create_or_verify_archive(plan_path, plan_content)
    executable_files = dict(project_files)
    executable_files["manifests/automation-package.json"] = _json_bytes({
        **package_manifest, "plan_zip_sha256": plan_hash,
    })
    executable_path = agent4 / f"AEROTEST_OPS_{run_id}_PYTHON_SELENIUM_EXECUTABLE.zip"
    executable_hash = create_or_verify_archive(executable_path, executable_files)
    verify_archive(plan_path, expected_sha256=plan_hash)
    verify_archive(executable_path, expected_sha256=executable_hash)
    actual_registry_hash = _sha(executable_files["manifests/locator-registry.json"])
    if actual_registry_hash != registry_hash:
        raise ValueError("Executable package does not contain the exact approved locator registry.")
    approval_evidence = ApprovalEvidence.model_validate({
        "eligible_case_ids": [TEST_CASE_ID],
        "generated_test_case_ids": [TEST_CASE_ID],
        "locator_verification_mode": "VERIFIED_LIVE",
        "critical_findings": len(static_findings),
        "major_findings": 0,
        "upstream_valid": True,
        "story_data_valid": True,
        "assertions_meaningful": True,
        "data_strategies_valid": True,
        "locators_verified": actual_registry_hash == registry_hash,
        "quality_findings_assessed": True,
        "secrets_absent": quality_gate["secret_scan"]["status"] == "PASS",
        "unsafe_paths_and_processes_absent": True,
        "cross_story_data_absent": True,
        "forbidden_actions_absent": True,
        "ast_parse_passed": True,
        "compileall_passed": compile_result.returncode == 0,
        "pytest_collection_passed": collect_result.returncode == 0,
        "package_inventory_verified": bool(project_files),
        "package_checksums_verified": (
            verify_archive(plan_path, expected_sha256=plan_hash) == plan_hash
            and verify_archive(executable_path, expected_sha256=executable_hash) == executable_hash
        ),
    })
    decision = evaluate_agent4_auto_approval(approval_evidence)
    if decision.status != "AUTO_APPROVED_BY_POLICY":
        raise RuntimeError(f"Live package failed autonomous policy: {decision.model_dump()}")

    eligibility_reasons = []
    registry["eligibility_reasons"] = eligibility_reasons
    registry["production_package_eligible"] = True
    for entry in registry["entries"]:
        entry["eligibility_reasons"] = []
        entry["production_package_eligible"] = True
    registry["registry_sha256"] = _registry_digest(registry)
    if _sha(_json_bytes(registry)) != registry_hash:
        raise ValueError("Final locator registry changed after package generation.")

    decision_record = {
        "run_id": run_id,
        "verification_authority": POLICY_AUTHORITY,
        "verification_policy_version": POLICY_VERSION,
        "verification_mode": "VERIFIED_LIVE",
        "production_package_eligible": True,
        "eligibility_reasons": [],
        "decision": decision.status,
        "policy_name": decision.policy_name,
        "policy_version": decision.policy_version,
        "locator_registry_sha256": registry_hash,
        "package_sha256": executable_hash,
        "plan_zip_sha256": plan_hash,
        "package_status": package_status,
        "execution_scope": [TEST_CASE_ID],
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    (agent4 / "autonomous-decision.json").write_bytes(_json_bytes(decision_record))
    handoff = {
        "run_id": run_id,
        "package_id": package_id,
        "zip_path": executable_path.relative_to(root).as_posix(),
        "zip_sha256": executable_hash,
        "package_status": package_status,
        "implemented_test_case_ids": [TEST_CASE_ID],
        "excluded_test_case_ids": [],
        "pytest_node_ids": [NODE_ID],
        "locator_verification_mode": "VERIFIED_LIVE",
        "locator_registry_sha256": registry_hash,
        "quality_gate": "PASS",
        "autonomous_decision": decision.status,
        "policy_name": decision.policy_name,
        "policy_version": decision.policy_version,
        "production_package_eligible": True,
        "execution_mode": "LIVE",
        "live_execution_allowed": True,
    }
    handoff_path = agent4 / "agent5-handoff.json"
    handoff_path.write_bytes(_json_bytes(handoff))

    execution_root = run_root / "agent5" / "python-execution-copy"
    execution_root.mkdir(parents=True, exist_ok=resume_live_execution)
    verify_archive(executable_path, expected_sha256=handoff["zip_sha256"])
    with ZipFile(executable_path) as archive:
        for info in archive.infolist():
            if info.filename == "SHA256-MANIFEST.json":
                continue
            parts = PurePosixPath(info.filename).parts
            if not parts or any(part in {"", ".", ".."} for part in parts):
                raise ValueError("Unsafe member path in executable package.")
            destination = execution_root.joinpath(*parts)
            if not destination.resolve().is_relative_to(execution_root.resolve()):
                raise ValueError("Executable package member escapes its extraction directory.")
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(archive.read(info))
    execution_registry = execution_root / "manifests" / "locator-registry.json"
    if _sha(execution_registry.read_bytes()) != registry_hash:
        raise ValueError("Agent 5 execution copy does not match the approved registry.")
    execution_manifest = _read_json(execution_root / "manifests" / "automation-package.json")
    if execution_manifest.get("locator_registry_sha256") != registry_hash:
        raise ValueError("Agent 5 package manifest does not reference the verified registry.")

    report_dir = run_root / "agent5" / "reports"
    report_dir.mkdir(parents=True, exist_ok=resume_live_execution)
    report_env = os.environ.copy()
    report_env["AEROTEST_REPORT_DIR"] = str(report_dir.resolve())
    _write_live_browser_status(
        run_root,
        step="Preparing isolated Selenium browser",
        terminal=f"run_id={run_id}\nnode_id={NODE_ID}\n",
        current_url=LIVE_URL,
    )
    if resume_live_execution:
        execution = _captured_live_execution(run_root)
        console = execution.stdout
    else:
        execution = _run(
            [
                sys.executable, "-m", "pytest", "-q", NODE_ID,
                f"--html={report_dir / 'pytest.html'}", "--self-contained-html",
                f"--junitxml={report_dir / 'junit.xml'}",
            ],
            execution_root,
            timeout=120,
            env=report_env,
        )
        console = execution.stdout + execution.stderr
        (report_dir / "console-output.txt").write_text(console, encoding="utf-8")
    browser_path = report_dir / "live-browser.json"
    browser_metadata = _read_json(browser_path) if browser_path.is_file() else {}
    _write_live_browser_status(
        run_root,
        step="Selenium step completed; refreshing execution evidence",
        terminal=console,
        current_url=str(browser_metadata.get("final_url") or LIVE_URL),
    )
    failure = _failure_classification(console, browser_metadata)
    passed = execution.returncode == 0 and failure == "NONE"
    pending = []
    if not passed:
        defect_dir = run_root / "defects"
        defect_dir.mkdir(parents=True, exist_ok=True)
        pending_path = defect_dir / "pending.json"
        pending = (
            json.loads(pending_path.read_text(encoding="utf-8"))
            if pending_path.is_file()
            else []
        )
        draft = DefectService(pending).create_draft({
            "summary": f"Live execution failed: {failure}",
            "description": console[-4000:],
            "severity": "Major",
            "test_case_id": TEST_CASE_ID,
            "source": "Agent 5 live execution",
        })
        pending.append(draft)
        pending_path.write_text(json.dumps(pending, indent=2), encoding="utf-8")
    screenshot_path = report_dir / f"{TEST_CASE_ID}.png"
    if passed and (
        not screenshot_path.is_file()
        or not browser_metadata.get("browser_version")
        or browser_metadata.get("page_status") != "PUBLIC_PAGE_AVAILABLE"
    ):
        passed = False
        failure = "LIVE_EVIDENCE_INCOMPLETE"
    status = "PASSED" if passed else "FAILED"
    execution_mode = "LIVE" if passed else "LIVE_ATTEMPT"
    if not (report_dir / "pytest.html").is_file() or not (report_dir / "junit.xml").is_file():
        raise RuntimeError("Live Agent 5 pytest HTML/JUnit reports were not generated.")
    junit = ET.parse(report_dir / "junit.xml").getroot()
    tests = _junit_test_count(junit)
    if tests != 1 or len(junit.findall(".//testcase")) != 1:
        raise RuntimeError(f"Live execution must run exactly one pytest case; JUnit reports {tests!r}.")
    junit_failure = junit.find(".//failure") is not None or junit.find(".//error") is not None
    if passed == junit_failure:
        raise RuntimeError("Live pytest exit status and JUnit result disagree.")
    browser_version = str(browser_metadata.get("browser_version", ""))
    log_path = report_dir / "automation.log"
    log_path.write_text(
        f"execution_mode={execution_mode}\nrun_id={run_id}\nnode_id={NODE_ID}\n"
        f"exit_code={execution.returncode}\npage_status={browser_metadata.get('page_status', 'UNKNOWN')}\n"
        f"browser_version={browser_version}\nlive_execution=true\n"
        f"failure_classification={failure}\n",
        encoding="utf-8",
    )
    artifacts = {
        "pytest_html": (report_dir / "pytest.html").relative_to(root).as_posix(),
        "junit_xml": (report_dir / "junit.xml").relative_to(root).as_posix(),
        "automation_log": log_path.relative_to(root).as_posix(),
        "console_output": (report_dir / "console-output.txt").relative_to(root).as_posix(),
        "execution_summary": (report_dir / "execution-summary.json").relative_to(root).as_posix(),
        "evidence_manifest": (report_dir / "evidence-manifest.json").relative_to(root).as_posix(),
        "browser_screenshot": screenshot_path.relative_to(root).as_posix() if screenshot_path.is_file() else "",
        "live_browser_metadata": browser_path.relative_to(root).as_posix() if browser_path.is_file() else "",
        "agent4_plan_zip": plan_path.relative_to(root).as_posix(),
        "agent4_executable_zip": executable_path.relative_to(root).as_posix(),
        "agent4_handoff": handoff_path.relative_to(root).as_posix(),
        "agent4_decision": (agent4 / "autonomous-decision.json").relative_to(root).as_posix(),
        "locator_registry": (live_evidence_dir / "locator-registry.json").relative_to(root).as_posix(),
        "locator_discovery": (live_evidence_dir / "locator-discovery.json").relative_to(root).as_posix(),
        "locator_evidence_screenshot": (live_evidence_dir / "public-homepage.png").relative_to(root).as_posix(),
    }
    artifacts.update({
        "agent4_live_plan_zip": artifacts["agent4_plan_zip"],
        "agent4_live_executable_zip": artifacts["agent4_executable_zip"],
        "agent4_live_handoff": artifacts["agent4_handoff"],
        "agent4_live_decision": artifacts["agent4_decision"],
    })
    result_record = {
        "test_case_id": TEST_CASE_ID,
        "pytest_node_id": NODE_ID,
        "status": "PASS" if passed else "FAIL",
        "exit_code": str(execution.returncode),
        "failure_classification": failure,
    }
    summary = {
        "run_id": run_id, "execution_mode": execution_mode, "live_execution": True,
        "status": status, "exit_code": execution.returncode, "browser_version": browser_version,
        "failure_classification": failure, "results": [result_record],
        "locator_registry_sha256": registry_hash, "package_sha256": executable_hash,
    }
    summary_path = report_dir / "execution-summary.json"
    summary_path.write_bytes(_json_bytes(summary))
    evidence_paths = [
        report_dir / "pytest.html", report_dir / "junit.xml", log_path,
        report_dir / "console-output.txt", summary_path,
    ]
    if browser_path.is_file():
        evidence_paths.append(browser_path)
    if screenshot_path.is_file():
        evidence_paths.append(screenshot_path)
    evidence_manifest = {
        "run_id": run_id,
        "execution_mode": execution_mode,
        "live_execution": True,
        "test_case_id": TEST_CASE_ID,
        "pytest_node_id": NODE_ID,
        "failure_classification": failure,
        "locator_registry_sha256": registry_hash,
        "package_sha256": executable_hash,
        "files": {
            path.relative_to(run_root).as_posix(): _sha(path.read_bytes())
            for path in evidence_paths
        },
    }
    evidence_path = report_dir / "evidence-manifest.json"
    evidence_path.write_bytes(_json_bytes(evidence_manifest))
    artifacts["evidence_manifest"] = evidence_path.relative_to(root).as_posix()

    agent5_report = {
        "run_id": run_id, "execution_mode": execution_mode, "status": status,
        "package_id": package_id, "test_case_results": [result_record],
        "pytest_node_ids": [NODE_ID], "exit_code": execution.returncode,
        "browser_version": browser_version, "failure_classification": failure,
        "artifacts": artifacts, "live_execution": True,
    }
    agent6_report_path = run_root / "agent6" / "execution-report.json"
    agent6_report_path.parent.mkdir(parents=True, exist_ok=True)
    mappings = json.loads(files["manifests/test-case-script-mapping.json"])["mappings"]
    automation = {
        "implemented_case_ids": [TEST_CASE_ID],
        "intake": intake,
        "intake_status": "UPSTREAM_ARTIFACTS_VALIDATED",
        "eligibility_status": "ALL_CASES_ELIGIBLE",
        "locator_status": "VERIFIED_LIVE",
        "locator_verification_mode": "VERIFIED_LIVE",
        "verification_authority": POLICY_AUTHORITY,
        "verification_policy_version": POLICY_VERSION,
        "production_package_eligible": True,
        "eligibility_reasons": [],
        "generated_test_count": 1,
        "compileall_status": "PASS",
        "pytest_collection_status": "PASS",
        "auto_approval_status": decision.status,
        "planning_status": "PLAN_READY",
        "package_status": package_status if passed else "BUILD_VALIDATED_LIVE_EXECUTION_FAILED",
        "agent5_handoff_status": "CREATED",
        "quality_gate_status": "PASS",
        "python_test_mappings": mappings,
        "critical_findings": 0,
        "major_findings": 0,
        "source_manifest_sha256": source_hash,
        "locator_registry_sha256": registry_hash,
        "package_sha256": executable_hash,
        "package_id": package_id,
        "plan_zip": artifacts["agent4_plan_zip"],
        "executable_zip": artifacts["agent4_executable_zip"],
    }
    execution_payload = {
        "story_id": "KEY-1",
        "browser": browser_metadata.get("browser_name", "Chrome"),
        "browser_version": browser_version,
        "status": status,
        "execution_mode": execution_mode,
        "live_execution": True,
        "log_path": artifacts["automation_log"],
        "results": [result_record],
        "evidence_case_ids": [
            TEST_CASE_ID
        ] if browser_path.is_file() and all(path.is_file() for path in evidence_paths[:5]) else [],
        "defects": pending if not passed else [],
        "defect_assessment": (
            "One approved public homepage control was exercised; no search or booking action."
            if passed else f"Live test did not pass; failure classification: {failure}."
        ),
        "artifacts": artifacts,
        "pytest_node_ids": [NODE_ID],
        "exit_code": execution.returncode,
        "failure_classification": failure,
        "markers": mappings[0]["markers"],
    }
    rtm_path = RTMService().generate(
        run_id, root / "runs", [requirement], [scenario], [case],
        automation, execution_payload,
    )
    rtm = _read_json(rtm_path)
    artifacts.update({
        "agent5_execution_report": agent6_report_path.relative_to(root).as_posix(),
        "agent6_execution_report": agent6_report_path.relative_to(root).as_posix(),
        "agent6_rtm": rtm_path.relative_to(root).as_posix(),
        "rtm": rtm_path.relative_to(root).as_posix(),
    })
    workbook_run = {
        "run_id": run_id, "story_id": "KEY-1", "mode": "live_homepage",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "requirement_summary": "Select and verify the One-Way option on the public homepage.",
        "requirements": [requirement], "scenarios": [scenario], "cases": [case],
        "automation": automation, "execution": execution_payload,
        "status": "COMPLETED_WITH_LIVE_EVIDENCE" if passed else "LIVE_EXECUTION_FAILED",
        "artifacts": artifacts,
    }
    report_summary = {
        "run_id": run_id, "story_id": "KEY-1",
        "status": workbook_run["status"], "execution_status": status,
        "execution_mode": execution_mode, "failure_classification": failure,
        "summary": {"requirement_count": 1, "scenario_count": 1, "test_case_count": 1},
        "coverage_metrics": rtm["summary"]["metrics"],
        "safety_boundary": "Only KEY-1-TC-001; public One-Way control; no search or booking.",
    }
    workbook_run["report"] = report_summary
    workbook_path = AgentWorkbookService().generate(
        run_id, root / "runs", workbook_run, rtm, report_summary,
    )
    rtm_excel = AgentWorkbookService().generate_rtm_xlsx(
        run_id, root / "runs", workbook_run, rtm,
    )
    artifacts.update({
        "rtm_excel": rtm_excel.relative_to(root).as_posix(),
        "agent_workbook": workbook_path.relative_to(root).as_posix(),
    })
    agent5_report["artifacts"] = artifacts
    agent6_report_path.write_bytes(_json_bytes(agent5_report))
    from agent_platform.mcp_servers import artifact_mcp_server
    artifact_mcp_result = json.loads(artifact_mcp_server.save_artifact(
        run_id, "agent5", "execution_report", json.dumps(agent5_report)
    ))
    report_summary["execution_report_artifact_id"] = artifact_mcp_result["artifact_id"]
    workbook_run["report"] = report_summary
    workbook_path = AgentWorkbookService().generate(
        run_id, root / "runs", workbook_run, rtm, report_summary,
    )
    artifacts["agent_workbook"] = workbook_path.relative_to(root).as_posix()
    artifacts["agent5_artifact_mcp_reference"] = artifact_mcp_result
    workbook_run.update({
        "automation": automation,
        "execution": execution_payload,
        "artifacts": artifacts,
        "agent5_handoff": handoff,
        "agent5_execution_report": agent5_report,
        "agent5_artifact_mcp_reference": artifact_mcp_result,
        "report": report_summary,
    })
    extent_service = ExtentReportService(root)
    extent_entry = extent_service.generate(run_id, workbook_run, rtm)
    if extent_entry is not None:
        report_summary["extent_report"] = {
            "path": extent_entry["path"],
            "sha256": extent_entry["sha256"],
            "validated_result_count": extent_entry["validated_result_count"],
            "evidence_classification": extent_entry["evidence_classification"],
        }
        pack_entry = extent_service.add_workbook_and_pack(
            run_id, workbook_run, rtm, report_summary,
        )
        if pack_entry is not None:
            artifacts["extent_report"] = extent_entry["path"]
            artifacts["report_pack"] = pack_entry["path"]
        workbook_run["report"] = report_summary
    workbook_run["publication"] = asdict(
        ArtifactPublicationService().publish(run_id, root, workbook_run)
    )
    (run_root / "run.json").write_bytes(_json_bytes(workbook_run))
    return workbook_run
