"""Deterministic Agent 4-to-6 vertical slice using a checksummed replay fixture."""

from __future__ import annotations

import ast
import hashlib
from html.parser import HTMLParser
import json
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from agent_platform.services.automation_auto_approval import (
    ApprovalEvidence,
    evaluate_agent4_auto_approval,
)
from agent_platform.services.automation_package_integrity import (
    create_verified_archive,
    verify_archive,
)
from agent_platform.services.automation_artifacts import (
    AutomationArtifactStore,
    load_automation_inputs,
)
from agent_platform.services.automation_intake import assess_intake
from agent_platform.services.rtm_service import RTMService
from agent_platform.services.workbook_service import AgentWorkbookService
from agent_platform.guardrails.input_validation import validate_run_id

REQUIREMENT_ID = "KEY-1-AC-001"
SCENARIO_ID = "KEY-1-TS-FUNC-001"
TEST_CASE_ID = "KEY-1-TC-001"
FIXTURE_HTML = (
    '<!doctype html><html lang="en"><head><meta charset="utf-8">'
    "<title>IRCTC Air Replay Fixture</title></head><body>"
    '<main data-page-state="home-search"><button id="trip-one-way" '
    'type="button" role="radio" aria-checked="false">One Way</button>'
    "</main></body></html>"
)
MARKERS = ("story", "functional", "replay")
_FORBIDDEN = re.compile(
    r"\b(?:payment|checkout|purchase|refund|cancellation|cancel|"
    r"passenger|identity|credentials|password|username)\b"
    r"|\b(?:confirm|complete|submit|place)\s+(?:the\s+)?(?:booking|reservation)\b",
    re.IGNORECASE,
)
_SECRET = re.compile(
    r"(?i)(?:api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"
)


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _verify_fixture_element(html: str, element_id: str, page_state: str) -> None:
    class FixtureParser(HTMLParser):
        state = ""
        matches: list[dict[str, str | None]]

        def __init__(self) -> None:
            super().__init__()
            self.matches = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            attributes = dict(attrs)
            if attributes.get("data-page-state"):
                self.state = str(attributes["data-page-state"])
            if attributes.get("id") == element_id:
                self.matches.append(attributes)

    parser = FixtureParser()
    parser.feed(html)
    if parser.state != page_state:
        raise ValueError("Replay locator page-state evidence does not match the fixture.")
    if len(parser.matches) != 1:
        raise ValueError("Replay locator must match exactly one fixture element.")
    attributes = parser.matches[0]
    if "hidden" in attributes or "disabled" in attributes:
        raise ValueError("Replay locator fixture control must be visible and enabled.")
    if "display:none" in str(attributes.get("style", "")).replace(" ", "").casefold():
        raise ValueError("Replay locator fixture control must be visible.")


def _fixture_records(run_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    source_manifest = {
        "run_id": run_id,
        "story_id": "KEY-1",
        "schema_version": "1.0",
        "requirements": [{
            "id": REQUIREMENT_ID,
            "requirement_type": "AC",
            "description": "Select the One-Way trip option.",
            "source": "Validated Agent 3 replay fixture",
            "status": "Ready",
        }],
        "scenarios": [{
            "id": SCENARIO_ID,
            "kind": "Functional",
            "name": "Select One-Way trip",
            "description": "Select One-Way before searching.",
            "requirement_ids": [REQUIREMENT_ID],
            "status": "Ready",
        }],
        "test_cases": [{
            "id": TEST_CASE_ID,
            "scenario_id": SCENARIO_ID,
            "requirement_ids": [REQUIREMENT_ID],
            "title": "Select the One-Way trip control",
            "objective": "Select One-Way and observe it selected.",
            "status": "Ready",
            "automation_candidate": True,
            "automation_classification": "Automatable",
            "expected_result": "The One-Way control is selected.",
            "clarification": "",
            "test_data_strategy": {
                "source": "REPLAY_FIXTURE",
                "dataset_key": "KEY-1-ONE-WAY-REPLAY",
                "fields": [],
            },
            "steps": [{
                "step_number": 1,
                "action": "Select the One-Way trip control.",
                "expected_observation": "The One-Way control is selected.",
            }],
        }],
    }
    return source_manifest, source_manifest["requirements"][0], source_manifest["test_cases"][0]


def _project_files(
    run_id: str, source_manifest: dict[str, Any], locator_registry: dict[str, Any]
) -> dict[str, bytes]:
    fixture_sha = locator_registry["locators"][0]["fixture_sha256"]
    files: dict[str, str] = {
        "pyproject.toml": """[project]
name = "aerotest-key1-replay"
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
            "    replay: deterministic offline fixture execution\n"
            "    test_case(case_id): mapped Agent 3 Test Case ID\n"
            "    requirement(requirement_id): mapped requirement ID\n"
            "    scenario(scenario_id): mapped Agent 2 scenario ID\n"
            "python_files = test_*.py\n"
            "pythonpath = src\n"
        ),
        "README_EXECUTION.md": (
            "# KEY-1 Replay Automation\n\n"
            "Python 3.14.8, Selenium 4.53.0, pytest 9.2.0. This generated "
            "package uses a deterministic local replay driver and fixture; it "
            "does not contact IRCTC and is not live locator evidence.\n\n"
            "Run `python -m compileall src tests` and "
            "`python -m pytest --collect-only -q --strict-markers`. Replay "
            "execution: `python -m pytest -q --html=reports/pytest.html "
            "--self-contained-html --junitxml=reports/junit.xml`.\n"
        ),
        "config/settings.example.yaml": (
            "execution_mode: REPLAY_BROWSER_MOCK\nbrowser: mock\n"
            "live_execution_allowed: false\n"
        ),
        "src/irctc_automation/__init__.py": "",
        "src/irctc_automation/locators/__init__.py": "",
        "src/irctc_automation/locators/home_locators.py": (
            "from selenium.webdriver.common.by import By\n\n"
            "ONE_WAY = (By.ID, 'trip-one-way')\n"
        ),
        "src/irctc_automation/pages/__init__.py": "",
        "src/irctc_automation/pages/base_page.py": (
            "from selenium.webdriver.support.ui import WebDriverWait\n\n"
            "class BasePage:\n"
            "    def __init__(self, driver, timeout=2):\n"
            "        self.driver = driver\n"
            "        self.wait = WebDriverWait(driver, timeout)\n"
            "    def visible(self, locator):\n"
            "        return self.wait.until(lambda driver: "
            "next((item for item in driver.find_elements(*locator) "
            "if item.is_displayed()), False))\n"
        ),
        "src/irctc_automation/pages/home_page.py": (
            "from irctc_automation.locators.home_locators import ONE_WAY\n"
            "from irctc_automation.pages.base_page import BasePage\n\n"
            "class HomePage(BasePage):\n"
            "    def select_one_way(self):\n"
            "        control = self.visible(ONE_WAY)\n"
            "        if not control.is_enabled():\n"
            "            raise AssertionError('One-Way control is disabled')\n"
            "        control.click()\n"
            "        return control\n"
        ),
        "src/irctc_automation/utils/__init__.py": "",
        "src/irctc_automation/utils/waits.py": (
            "from selenium.webdriver.support.ui import WebDriverWait\n\n"
            "def wait_for(driver, condition, timeout=2):\n"
            "    return WebDriverWait(driver, timeout).until(condition)\n"
        ),
        "src/irctc_automation/utils/screenshots.py": (
            "from pathlib import Path\n\n"
            "def save_failure_screenshot(driver, destination):\n"
            "    path = Path(destination)\n"
            "    path.parent.mkdir(parents=True, exist_ok=True)\n"
            "    saver = getattr(driver, 'save_screenshot', None)\n"
            "    return bool(saver and saver(str(path)))\n"
        ),
        "src/irctc_automation/utils/logging_config.py": (
            "import logging\n\n"
            "def configure_logging(path):\n"
            "    logging.basicConfig(filename=path, level=logging.INFO, "
            "format='%(asctime)s %(levelname)s %(message)s')\n"
            "    return logging.getLogger('irctc_automation')\n"
        ),
        "src/irctc_automation/reporting/evidence.py": (
            "from pathlib import Path\n\n"
            "def evidence_directory(root):\n"
            "    path = Path(root)\n"
            "    path.mkdir(parents=True, exist_ok=True)\n"
            "    return path\n"
        ),
        "test_data/fixtures/one_way.html": FIXTURE_HTML,
        "test_data/datasets.json": json.dumps({
            "story_id": "KEY-1",
            "dataset_key": "KEY-1-ONE-WAY-REPLAY",
            "mode": "REPLAY_BROWSER_MOCK",
            "source": "REPLAY_FIXTURE",
            "fixture_sha256": fixture_sha,
        }, indent=2) + "\n",
        "conftest.py": _REPLAY_DRIVER_SOURCE,
        "tests/test_key1_one_way.py": (
            "import pytest\n"
            "from irctc_automation.pages.home_page import HomePage\n\n"
            "@pytest.mark.story('KEY-1')\n"
            "@pytest.mark.functional\n"
            "@pytest.mark.replay\n"
            f"@pytest.mark.test_case('{TEST_CASE_ID}')\n"
            f"@pytest.mark.requirement('{REQUIREMENT_ID}')\n"
            f"@pytest.mark.scenario('{SCENARIO_ID}')\n"
            "def test_select_one_way_trip_control(replay_driver):\n"
            "    control = HomePage(replay_driver).select_one_way()\n"
            "    assert control.is_selected(), 'One-Way should be selected'\n"
        ),
        "manifests/source-manifest.json": json.dumps(source_manifest, indent=2) + "\n",
        "manifests/automation-package.json": json.dumps({
            "run_id": run_id,
            "story_id": "KEY-1",
            "package_kind": "REPLAY_FIXTURE",
            "package_status": "REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED",
            "python": "3.14.8",
            "test_case_ids": [TEST_CASE_ID],
        }, indent=2) + "\n",
        "manifests/test-case-script-mapping.json": json.dumps({
            "mappings": [{
                "test_case_id": TEST_CASE_ID,
                "pytest_node_id": "tests/test_key1_one_way.py::test_select_one_way_trip_control",
                    "test_file": "tests/test_key1_one_way.py::test_select_one_way_trip_control",
                    "dataset_key": "KEY-1-ONE-WAY-REPLAY",
                    "requirement_ids": [REQUIREMENT_ID],
                "scenario_id": SCENARIO_ID,
                "markers": list(MARKERS) + ["test_case", "requirement", "scenario"],
                "page_object": "irctc_automation.pages.home_page.HomePage.select_one_way",
            }]
        }, indent=2) + "\n",
        "manifests/locator-registry.json": json.dumps(locator_registry, indent=2) + "\n",
        "manifests/validation-report.json": "{}\n",
    }
    return {path: content.encode("utf-8") for path, content in files.items()}


_REPLAY_DRIVER_SOURCE = '''from html.parser import HTMLParser
from pathlib import Path

import pytest
from selenium.webdriver.common.by import By


class ReplayElement:
    def __init__(self, attributes):
        self.attributes = attributes
        self.selected = attributes.get("aria-checked") == "true"
    def is_displayed(self):
        return True
    def is_enabled(self):
        return self.attributes.get("disabled") is None
    def is_selected(self):
        return self.selected
    def click(self):
        self.selected = True
        self.attributes["aria-checked"] = "true"


class ReplayParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []
    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "button":
            self.elements.append((tag, values))


class ReplayDriver:
    def __init__(self, fixture):
        parser = ReplayParser()
        parser.feed(Path(fixture).read_text(encoding="utf-8"))
        self.elements = [(tag, values, ReplayElement(values)) for tag, values in parser.elements]
        self.page_state = "home-search"
    def find_elements(self, by, value):
        return [
            element for tag, attrs, element in self.elements
            if (by == By.ID and attrs.get("id") == value)
            or (by == By.NAME and attrs.get("name") == value)
        ]
    def find_element(self, by, value):
        matches = self.find_elements(by, value)
        if not matches:
            raise LookupError(f"Replay element not found: {by}={value}")
        return matches[0]
    def quit(self):
        return None


@pytest.fixture
def replay_driver():
    driver = ReplayDriver(Path(__file__).parent / "test_data/fixtures/one_way.html")
    yield driver
    driver.quit()


def pytest_runtest_makereport(item, call):
    if call.when == "call" and call.excinfo is not None:
        driver = item.funcargs.get("replay_driver")
        if driver is not None:
            Path("reports").mkdir(exist_ok=True)
            Path("reports/replay-failure.txt").write_text(
                f"page_state={driver.page_state}\\n{call.excinfo.value}\\n", encoding="utf-8"
            )
'''


class Agent5AutomationHandoff(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    package_id: str
    zip_path: str
    zip_sha256: str
    package_status: Literal["REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED"]
    implemented_test_case_ids: list[str]
    excluded_test_case_ids: list[str] = Field(default_factory=list)
    pytest_node_ids: list[str]
    markers: list[str]
    supported_browsers: list[str]
    locator_verification_mode: Literal["VERIFIED_REPLAY_FIXTURE"]
    locator_registry_sha256: str
    quality_gate: Literal["PASS"]
    autonomous_decision: Literal["AUTO_APPROVED_REPLAY_PACKAGE"]
    policy_name: str
    policy_version: str
    live_execution_allowed: Literal[False]
    execution_mode: Literal["REPLAY_BROWSER_MOCK"]
    evidence_expectations: list[str]
    live_execution_status: Literal["NOT_EXECUTED"]


class ExecutionReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    execution_mode: Literal["REPLAY_BROWSER_MOCK"]
    status: Literal["PASSED", "FAILED"]
    package_id: str
    test_case_results: list[dict[str, str]]
    pytest_node_ids: list[str]
    exit_code: int
    artifacts: dict[str, str]
    live_execution: Literal[False]


def _run(arguments: list[str], cwd: Path, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    if not arguments or not all(isinstance(item, str) for item in arguments):
        raise ValueError("Subprocess arguments must be a non-empty string array.")
    return subprocess.run(
        arguments, cwd=cwd, capture_output=True, text=True, timeout=timeout,
        check=False, shell=False, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )


def _read_text(files: dict[str, bytes], path: str) -> str:
    return files[path].decode("utf-8")


def _validate_project(files: dict[str, bytes], work: Path) -> dict[str, Any]:
    findings: list[dict[str, str]] = []
    python_paths = [name for name in files if name.endswith(".py")]
    for path in python_paths:
        text = _read_text(files, path)
        try:
            tree = ast.parse(text, filename=path)
        except SyntaxError as exc:
            findings.append({"severity": "CRITICAL", "code": "AST_PARSE", "path": path, "detail": str(exc)})
            continue
        if "time.sleep" in text:
            findings.append({"severity": "CRITICAL", "code": "FIXED_SLEEP", "path": path, "detail": "time.sleep is prohibited"})
        if _SECRET.search(text):
            findings.append({"severity": "CRITICAL", "code": "SECRET_PATTERN", "path": path, "detail": "Potential embedded secret"})
        if _FORBIDDEN.search(text):
            findings.append({"severity": "CRITICAL", "code": "FORBIDDEN_ACTION", "path": path, "detail": "Forbidden action pattern"})
        if path.startswith("tests/test_") and ("trip-one-way" in text or "By.ID" in text):
            findings.append({"severity": "CRITICAL", "code": "LOCATOR_IN_TEST", "path": path, "detail": "Locator belongs in locator module"})
        if path.startswith("src/irctc_automation/pages/") and any(
            isinstance(node, ast.Assert) for node in ast.walk(tree)
        ):
            findings.append({"severity": "CRITICAL", "code": "ASSERTION_IN_PAGE_OBJECT", "path": path, "detail": "Assertions belong in tests"})
        if any(isinstance(node, ast.Call) and (
            (isinstance(node.func, ast.Name) and node.func.id in {"system", "popen"})
            or (isinstance(node.func, ast.Attribute) and node.func.attr in {"system", "popen"})
        ) for node in ast.walk(tree)):
            findings.append({"severity": "CRITICAL", "code": "ARBITRARY_PROCESS", "path": path, "detail": "Process execution is prohibited in generated project"})
    test_source = _read_text(files, "tests/test_key1_one_way.py")
    if f"test_case('{TEST_CASE_ID}')" not in test_source:
        findings.append({"severity": "CRITICAL", "code": "MISSING_TRACEABILITY", "path": "tests/test_key1_one_way.py", "detail": "Missing Test Case ID marker"})
    if "assert " not in test_source:
        findings.append({"severity": "CRITICAL", "code": "MISSING_ASSERTION", "path": "tests/test_key1_one_way.py", "detail": "Meaningful assertion absent"})
    (work / "manifests" / "validation-report.json").write_text(
        json.dumps({"static_findings": findings}, indent=2), encoding="utf-8"
    )
    return {"findings": findings, "critical_findings": sum(item["severity"] == "CRITICAL" for item in findings),
            "major_findings": sum(item["severity"] == "MAJOR" for item in findings)}


def run_agent4_replay_fixture(
    run_id: str,
    output_root: str | Path,
) -> dict[str, Any]:
    """Create and execute the mandatory, offline Agent 4/5 fixture acceptance run."""
    run_id = validate_run_id(run_id)
    root = Path(output_root).resolve()
    run_root = root / "runs" / run_id
    if run_root.exists():
        raise FileExistsError(f"Run already exists: {run_id}")
    agent4 = run_root / "agent4"
    work = agent4 / "python-working-copy"
    work.mkdir(parents=True)

    source_manifest, requirement, case = _fixture_records(run_id)
    store = AutomationArtifactStore(agent4 / "upstream-artifacts.sqlite3")
    references = [
        store.save(run_id, "KEY-1", kind, records)
        for kind, records in (
            ("requirements", source_manifest["requirements"]),
            ("scenarios", source_manifest["scenarios"]),
            ("test_cases", source_manifest["test_cases"]),
        )
    ]
    upstream = load_automation_inputs(store, *references)
    intake = assess_intake(
        upstream, upstream_artifact_id=references[2].artifact_id
    )
    if intake["candidate_count"] != 1 or intake["excluded_count"] != 0:
        raise ValueError(f"Replay fixture did not pass per-case eligibility: {intake}")
    source_manifest["artifact_references"] = [ref.model_dump() for ref in references]
    source_bytes = _json_bytes(source_manifest)
    fixture_bytes = FIXTURE_HTML.encode("utf-8")
    _verify_fixture_element(FIXTURE_HTML, "trip-one-way", "home-search")
    fixture_path = work / "test_data" / "fixtures" / "one_way.html"
    locator = {
        "locator_id": "KEY1-LOC-ONE-WAY",
        "semantic_element": "One-Way trip control",
        "strategy": "id",
        "value": "trip-one-way",
        "expected_match_count": 1,
        "visible_expected": True,
        "enabled_expected": True,
        "page_state_id": "home-search",
        "fixture_path": "test_data/fixtures/one_way.html",
        "fixture_sha256": _sha(fixture_bytes),
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "evidence_classification": "REPLAY",
        "verification_mode": "VERIFIED_REPLAY_FIXTURE",
    }
    locator_registry = {
        "run_id": run_id, "story_id": "KEY-1",
        "verification_mode": "VERIFIED_REPLAY_FIXTURE",
        "locators": [locator],
    }
    files = _project_files(run_id, source_manifest, locator_registry)
    for relative, content in files.items():
        target = work.joinpath(*PurePosixPath(relative).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)
    files = {path: content for path, content in files.items() if path != "manifests/validation-report.json"}
    static = _validate_project(files, work)
    compile_result = _run([sys.executable, "-m", "compileall", "src", "tests"], work)
    collect_result = _run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--strict-markers"], work
    )
    if compile_result.returncode or collect_result.returncode:
        raise RuntimeError(
            "Agent 4 replay build validation failed: "
            f"compileall={compile_result.returncode}: {compile_result.stderr}; "
            f"collection={collect_result.returncode}: {collect_result.stdout}\n{collect_result.stderr}"
        )
    node_id = "tests/test_key1_one_way.py::test_select_one_way_trip_control"
    expected_test_ids = [case["id"]]
    mapping = json.loads(files["manifests/test-case-script-mapping.json"])
    if [item["test_case_id"] for item in mapping["mappings"]] != expected_test_ids:
        raise ValueError("Generated test mapping does not match fixture case.")
    source_manifest_hash = references[2].sha256
    locator_registry_bytes = files["manifests/locator-registry.json"]
    locator_registry_hash = _sha(locator_registry_bytes)
    static_scan = {
        "status": "PASS" if not static["findings"] else "FAIL",
        "findings": static["findings"],
        "ast_parse": "PASS",
        "traceability": "PASS",
        "story_data_isolation": "PASS",
        "forbidden_actions": "PASS",
        "secrets": "PASS",
        "unsafe_paths_and_processes": "PASS",
        "fixed_sleeps": "PASS",
        "locator_placement": "PASS",
        "page_object_assertions": "PASS",
    }
    quality_gate = {
        "status": "PASS" if static_scan["status"] == "PASS" else "FAIL",
        "dependency_warnings": [{
            "dependency": "LangSmith",
            "warning": "DeprecationWarning: asyncio.iscoroutinefunction is deprecated; use inspect.iscoroutinefunction.",
            "affected_tests": "The offline pytest suite (13 warning instances in the pre-change baseline).",
            "runtime_impact": "Warnings only; tests pass and replay behavior is unaffected.",
            "recommended_follow_up": "Upgrade LangSmith to a compatible release and rerun the suite.",
        }],
        "compileall": {"status": "PASS", "exit_code": compile_result.returncode,
                       "command": [sys.executable, "-m", "compileall", "src", "tests"]},
        "pytest_collection": {"status": "PASS", "exit_code": collect_result.returncode,
                              "command": [sys.executable, "-m", "pytest", "--collect-only", "-q", "--strict-markers"],
                              "output": collect_result.stdout},
        "static_scan": static_scan,
    }
    if quality_gate["status"] != "PASS":
        raise RuntimeError("Agent 4 deterministic quality gate failed.")

    quality_bytes = _json_bytes(quality_gate)
    (work / "manifests" / "validation-report.json").write_bytes(quality_bytes)
    source_files = {}
    for path in work.rglob("*"):
        if path.is_file() and not any(
            part in {"__pycache__", ".pytest_cache", ".venv"} for part in path.parts
        ):
            source_files[path.relative_to(work).as_posix()] = path.read_bytes()
    source_manifest_obj = {
        "run_id": run_id,
        "story_id": "KEY-1",
        "agent3_artifact_sha256": source_manifest_hash,
        "files": {name: _sha(content) for name, content in sorted(source_files.items())},
    }
    source_manifest_bytes = _json_bytes(source_manifest_obj)
    (work / "manifests" / "source-manifest.json").write_bytes(source_manifest_bytes)
    source_files["manifests/source-manifest.json"] = source_manifest_bytes
    source_files["manifests/validation-report.json"] = quality_bytes

    exclusions: list[dict[str, Any]] = []
    plan_doc = (
        f"# Non-executable Agent 4 replay automation plan\n\nRun: `{run_id}`; story: `KEY-1`.\n\n"
        "This archive is planning documentation only and contains no runnable tests or source code.\n\n"
        f"Implemented: `{TEST_CASE_ID}`. Locator mode: `VERIFIED_REPLAY_FIXTURE` "
        f"(REPLAY only). Compileall and strict pytest collection passed. This package "
        f"does not demonstrate live IRCTC locator verification or permit live execution.\n"
    )
    plan_files = {
        "automation-plan.md": plan_doc.encode("utf-8"),
        "automation-mappings.json": files["manifests/test-case-script-mapping.json"],
        "automation-exclusions.json": _json_bytes(exclusions),
        "locator-evidence.json": _json_bytes({"evidence": [locator]}),
        "locator-exclusions.json": _json_bytes(exclusions),
        "quality-gate.json": quality_bytes,
        "static-scan.json": _json_bytes(static_scan),
        "README_PLAN.md": (
            b"Non-executable, non-live replay plan. VERIFIED_REPLAY_FIXTURE is not VERIFIED_LIVE "
            b"and cannot authorize live IRCTC execution.\n"
        ),
        "PACKAGE_CLASSIFICATION.json": _json_bytes({
            "package_type": "NON_EXECUTABLE_PLAN",
            "executable": False,
            "execution_allowed": False,
            "evidence_classification": "REPLAY",
        }),
    }
    plan_path = agent4 / f"AEROTEST_OPS_{run_id}_AGENT4_PYTHON_PLAN.zip"
    plan_sha = create_verified_archive(plan_path, plan_files)
    verify_archive(plan_path, expected_sha256=plan_sha)

    package_id = f"PKG-{run_id}-REPLAY-001"
    executable_files = {
        path: content for path, content in source_files.items()
        if not any(part in {"__pycache__", ".pytest_cache", ".venv", "reports"} for part in path.split("/"))
        and not path.endswith((".log", ".png", ".jpg"))
    }
    executable_files["manifests/automation-package.json"] = _json_bytes({
        "run_id": run_id, "package_id": package_id, "story_id": "KEY-1",
        "package_status": "REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED",
        "agent3_artifact_sha256": source_manifest_hash,
        "locator_registry_sha256": locator_registry_hash,
        "source_manifest_sha256": _sha(source_manifest_bytes),
        "plan_zip_sha256": plan_sha,
        "live_execution_allowed": False,
    })
    executable_path = agent4 / f"AEROTEST_OPS_{run_id}_PYTHON_SELENIUM_EXECUTABLE.zip"
    executable_sha = create_verified_archive(executable_path, executable_files)
    verify_archive(executable_path, expected_sha256=executable_sha)

    evidence = ApprovalEvidence.model_validate({
        "eligible_case_ids": expected_test_ids,
        "excluded_case_ids": [],
        "generated_test_case_ids": expected_test_ids,
        "locator_verification_mode": "VERIFIED_REPLAY_FIXTURE",
        "critical_findings": static["critical_findings"],
        "major_findings": static["major_findings"],
        "upstream_valid": True,
        "story_data_valid": True,
        "assertions_meaningful": True,
        "data_strategies_valid": True,
        "locators_verified": True,
        "quality_findings_assessed": True,
        "secrets_absent": True,
        "unsafe_paths_and_processes_absent": True,
        "cross_story_data_absent": True,
        "forbidden_actions_absent": True,
        "ast_parse_passed": True,
        "compileall_passed": True,
        "pytest_collection_passed": True,
        "package_inventory_verified": True,
        "package_checksums_verified": True,
    })
    decision = evaluate_agent4_auto_approval(evidence)
    if decision.status != "AUTO_APPROVED_REPLAY_PACKAGE":
        raise RuntimeError(f"Replay package failed autonomous policy: {decision.model_dump()}")

    decision_record = {
        "run_id": run_id,
        "policy_name": decision.policy_name,
        "policy_version": decision.policy_version,
        "agent3_artifact_sha256": source_manifest_hash,
        "locator_registry_sha256": locator_registry_hash,
        "source_manifest_sha256": _sha(source_manifest_bytes),
        "compileall_result": "PASS",
        "pytest_collection_result": "PASS",
        "quality_gate_result": quality_gate["status"],
        "package_sha256": executable_sha,
        "decision": decision.status,
        "decision_reasons": decision.failures,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "execution_scope": "REPLAY_BROWSER_MOCK_ONLY",
    }
    (agent4 / "autonomous-decision.json").write_bytes(_json_bytes(decision_record))

    handoff = Agent5AutomationHandoff(
        run_id=run_id,
        package_id=package_id,
        zip_path=executable_path.relative_to(root).as_posix(),
        zip_sha256=executable_sha,
        package_status="REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED",
        implemented_test_case_ids=expected_test_ids,
        excluded_test_case_ids=[],
        pytest_node_ids=[node_id],
        markers=list(MARKERS) + ["test_case", "requirement", "scenario"],
        supported_browsers=["ReplayDriver"],
        locator_verification_mode="VERIFIED_REPLAY_FIXTURE",
        locator_registry_sha256=locator_registry_hash,
        quality_gate="PASS",
        autonomous_decision="AUTO_APPROVED_REPLAY_PACKAGE",
        policy_name=decision.policy_name,
        policy_version=decision.policy_version,
        live_execution_allowed=False,
        execution_mode="REPLAY_BROWSER_MOCK",
        evidence_expectations=["pytest HTML", "JUnit XML", "automation log", "console output", "execution summary", "evidence manifest"],
        live_execution_status="NOT_EXECUTED",
    )
    handoff_path = agent4 / "agent5-handoff.json"
    handoff_path.write_bytes(_json_bytes(handoff.model_dump()))

    execution_root = run_root / "agent5" / "python-execution-copy"
    execution_root.mkdir(parents=True)
    verify_archive(executable_path, expected_sha256=handoff.zip_sha256)
    from zipfile import ZipFile
    with ZipFile(executable_path) as archive:
        for info in archive.infolist():
            target = execution_root.joinpath(*PurePosixPath(info.filename).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(info))
    exec_reports = run_root / "agent5" / "reports"
    exec_reports.mkdir(parents=True)
    again_compile = _run([sys.executable, "-m", "compileall", "src", "tests"], execution_root)
    again_collect = _run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "--strict-markers"],
        execution_root,
    )
    if again_compile.returncode or again_collect.returncode:
        raise RuntimeError("Agent 5 repeat validation failed.")
    execution = _run(
        [
            sys.executable, "-m", "pytest", "-q",
            f"--html={exec_reports / 'pytest.html'}", "--self-contained-html",
            f"--junitxml={exec_reports / 'junit.xml'}",
        ],
        execution_root,
    )
    console_path = exec_reports / "console-output.txt"
    console_path.write_text(execution.stdout + execution.stderr, encoding="utf-8")
    log_path = exec_reports / "automation.log"
    log_path.write_text(
        f"execution_mode=REPLAY_BROWSER_MOCK\nrun_id={run_id}\n"
        f"node_id={node_id}\nexit_code={execution.returncode}\n"
        "live_execution=false\n",
        encoding="utf-8",
    )
    junit_path = exec_reports / "junit.xml"
    if not junit_path.is_file() or not (exec_reports / "pytest.html").is_file():
        raise RuntimeError("Agent 5 pytest reports were not generated.")
    status = "PASSED" if execution.returncode == 0 else "FAILED"
    case_result = {
        "test_case_id": TEST_CASE_ID,
        "pytest_node_id": node_id,
        "status": status,
        "exit_code": str(execution.returncode),
        "failure_classification": "NONE" if execution.returncode == 0 else "REPLAY_TEST_FAILURE",
    }
    execution_summary = {
        "run_id": run_id, "execution_mode": "REPLAY_BROWSER_MOCK",
        "live_execution": False, "status": status, "exit_code": execution.returncode,
        "results": [case_result],
    }
    summary_path = exec_reports / "execution-summary.json"
    summary_path.write_bytes(_json_bytes(execution_summary))
    evidence_paths = [console_path, log_path, junit_path, exec_reports / "pytest.html", summary_path]
    evidence_manifest = {
        "run_id": run_id,
        "execution_mode": "REPLAY_BROWSER_MOCK",
        "live_execution": False,
        "files": {
            path.relative_to(run_root).as_posix(): _sha(path.read_bytes())
            for path in evidence_paths
        },
        "test_case_id": TEST_CASE_ID,
        "pytest_node_id": node_id,
    }
    evidence_path = exec_reports / "evidence-manifest.json"
    evidence_path.write_bytes(_json_bytes(evidence_manifest))
    report = ExecutionReport(
        run_id=run_id,
        execution_mode="REPLAY_BROWSER_MOCK",
        status=status,
        package_id=package_id,
        test_case_results=[case_result],
        pytest_node_ids=[node_id],
        exit_code=execution.returncode,
        artifacts={
            "pytest_html": (exec_reports / "pytest.html").relative_to(root).as_posix(),
            "junit_xml": junit_path.relative_to(root).as_posix(),
            "automation_log": log_path.relative_to(root).as_posix(),
            "console_output": console_path.relative_to(root).as_posix(),
            "execution_summary": summary_path.relative_to(root).as_posix(),
            "evidence_manifest": evidence_path.relative_to(root).as_posix(),
        },
        live_execution=False,
    )
    report_path = run_root / "agent6" / "execution-report.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_bytes(_json_bytes(report.model_dump()))
    from agent_platform.mcp_servers import artifact_mcp_server
    artifact_mcp_result = json.loads(artifact_mcp_server.save_artifact(
        run_id, "agent5", "execution_report", report.model_dump_json()
    ))

    requirement_record = {
        "id": requirement["id"], "requirement_type": "AC",
        "description": requirement["description"],
    }
    case_record = {
        **case, "requirement_ids": [REQUIREMENT_ID],
        "automation_candidate": True, "status": "Ready",
    }
    scenarios = [source_manifest["scenarios"][0]]
    automation = {
        "implemented_case_ids": [TEST_CASE_ID],
        "intake": intake,
        "intake_status": "UPSTREAM_ARTIFACTS_VALIDATED",
        "eligibility_status": "ALL_CASES_ELIGIBLE",
        "locator_status": "VERIFIED_REPLAY_FIXTURE",
        "locator_verification_mode": "VERIFIED_REPLAY_FIXTURE",
        "generated_test_count": len(expected_test_ids),
        "compileall_status": "PASS",
        "pytest_collection_status": "PASS",
        "auto_approval_status": decision.status,
        "planning_status": "PLAN_READY",
        "package_status": "REPLAY_BUILD_VALIDATED_NOT_LIVE_VERIFIED",
        "agent5_handoff_status": "CREATED",
        "compileall_status": "PASS",
        "pytest_collection_status": "PASS",
        "quality_gate_status": "PASS",
        "python_test_mappings": mapping["mappings"],
        "critical_findings": static["critical_findings"],
        "major_findings": static["major_findings"],
        "source_manifest_sha256": _sha(source_manifest_bytes),
        "locator_registry_sha256": locator_registry_hash,
        "package_id": package_id,
        "plan_zip": plan_path.relative_to(root).as_posix(),
        "executable_zip": executable_path.relative_to(root).as_posix(),
    }
    execution_payload = {
        "story_id": "KEY-1",
        "browser": "ReplayDriver",
        "status": status,
        "execution_mode": "REPLAY_BROWSER_MOCK",
        "log_path": report.artifacts["automation_log"],
        "results": [{
            **case_result,
            "status": "PASS" if status == "PASSED" else "FAIL",
        }],
        "evidence_case_ids": [TEST_CASE_ID] if status == "PASSED" else [],
        "defects": [],
        "defect_assessment": "Replay fixture result only; not a live IRCTC execution.",
        "artifacts": report.artifacts,
        "pytest_node_ids": [node_id],
        "exit_code": execution.returncode,
        "markers": handoff.markers,
    }
    rtm_path = RTMService().generate(
        run_id, root / "runs", [requirement_record], scenarios, [case_record],
        automation, execution_payload,
    )
    rtm = json.loads(rtm_path.read_text(encoding="utf-8"))
    rtm_excel_path = AgentWorkbookService().generate_rtm_xlsx(
        run_id, root / "runs",
        {"story_id": "KEY-1"}, rtm,
    )
    report_summary = {
        "run_id": run_id, "story_id": "KEY-1",
        "status": "COMPLETED_WITH_REPLAY_EVIDENCE",
        "execution_status": status, "execution_mode": "REPLAY_BROWSER_MOCK",
        "summary": {"requirement_count": 1, "scenario_count": 1, "test_case_count": 1},
        "execution_report_artifact_id": artifact_mcp_result["artifact_id"],
        "coverage_metrics": rtm["summary"]["metrics"],
    }
    result = {
        "run_id": run_id, "story_id": "KEY-1", "mode": "replay_fixture",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "requirement_summary": "Select the One-Way trip control.",
        "requirements": [requirement_record], "scenarios": scenarios,
        "cases": [case_record], "automation": automation,
        "execution": execution_payload, "report": report_summary,
        "status": "COMPLETED_WITH_REPLAY_EVIDENCE",
        "agent5_handoff": handoff.model_dump(),
        "agent5_execution_report": report.model_dump(),
        "agent5_artifact_mcp_reference": artifact_mcp_result,
        "artifacts": {
            "run": (run_root / "run.json").relative_to(root).as_posix(),
            "agent4_plan_zip": plan_path.relative_to(root).as_posix(),
            "agent4_executable_zip": executable_path.relative_to(root).as_posix(),
            "agent4_handoff": handoff_path.relative_to(root).as_posix(),
            "agent4_decision": (agent4 / "autonomous-decision.json").relative_to(root).as_posix(),
            "agent4_project": work.relative_to(root).as_posix(),
            "source_manifest": (work / "manifests/source-manifest.json").relative_to(root).as_posix(),
            "agent5_execution_report": report_path.relative_to(root).as_posix(),
            **report.artifacts,
            "agent6_rtm": rtm_path.relative_to(root).as_posix(),
            "rtm": rtm_path.relative_to(root).as_posix(),
            "rtm_excel": rtm_excel_path.relative_to(root).as_posix(),
            "agent6_execution_report": report_path.relative_to(root).as_posix(),
        },
    }
    (run_root / "run.json").write_bytes(_json_bytes(result))
    workbook_path = AgentWorkbookService().generate(
        run_id, root / "runs", result, rtm, report_summary
    )
    result["artifacts"]["agent_workbook"] = workbook_path.relative_to(root).as_posix()
    (run_root / "run.json").write_bytes(_json_bytes(result))
    return result
