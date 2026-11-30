from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from dataclasses import asdict
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse
from zipfile import ZipFile, ZIP_DEFLATED

from agent_platform.services.defect_service import DefectService, sanitize_defect_text
from agent_platform.services.oneway_source_datasets import oneway_source_datasets
from agent_platform.services.report_service import ReportService
from agent_platform.services.extent_report_service import ExtentReportService
from agent_platform.services.rtm_service import RTMService
from agent_platform.services.workbook_service import AgentWorkbookService
from agent_platform.services.artifact_publication import ArtifactPublicationService


LIVE_URL = "https://www.air.irctc.co.in/"
TEST_CASE_ID = "KEY-6-TC-029"
PYTEST_NODE = "tests/test_live_irctc.py::test_live_public_search_results"
STORY_LIVE_PYTEST_NODE = "tests/test_live_irctc.py::test_story_specific_live_public_behavior"
SUPPORTED_LIVE_STORY_KEYS = frozenset(f"KEY-{number}" for number in range(1, 8))


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _write_status(run_root: Path, step: str, terminal: str = "", current_url: str = LIVE_URL) -> None:
    path = run_root / "agent4" / "live-browser-status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "step": step,
        "terminal": terminal[-12000:],
        "current_url": current_url,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }, indent=2), encoding="utf-8")


def _create_zip(path: Path, files: dict[str, bytes]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        for name in sorted(files):
            archive.writestr(name, files[name])
    return _sha(path.read_bytes())


_AIRPORTS = {
    "BOM": "Mumbai",
    "DEL": "New Delhi",
    "MAA": "Chennai",
    "BLR": "Bengaluru",
    "HYD": "Hyderabad",
    "GOI": "Goa",
}


def _resolve_live_scope(run: dict[str, Any]) -> dict[str, Any]:
    story_id = str(run.get("story_id") or "")
    source_issue = run.get("source_issue")
    source_issue = source_issue if isinstance(source_issue, dict) else {}
    source = str(source_issue.get("raw_description") or source_issue.get("description") or "")

    def require_match(pattern: str, message: str) -> re.Match[str]:
        match = re.search(pattern, source, re.IGNORECASE)
        if match is None:
            raise ValueError(f"{story_id} live scope is missing source-backed data: {message}.")
        return match

    if story_id in {"KEY-1", "KEY-7"}:
        match = require_match(
            r"\b([A-Z]{3})\s+to\s+([A-Z]{3})[^\n]*?departure(?:\s+offset)?\s*\+?(\d+)\s+days?\b",
            "route and departure offset",
        )
        scope = {
            "capability": "ONE_WAY_PUBLIC_SEARCH",
            "trip_type": "One Way",
            "origin_code": match.group(1).upper(),
            "destination_code": match.group(2).upper(),
            "departure_offset_days": int(match.group(3)),
            "return_offset_days": None,
            "passengers": {"adults": 1, "children": 0, "infants": 0},
            "travel_class": "Economy",
            "submit_search": True,
        }
    elif story_id == "KEY-2":
        match = require_match(
            r"\b([A-Z]{3})\s+to\s+([A-Z]{3})\s*;\s*departure\s*\+?(\d+)\s+days?\s*;\s*return\s*\+?(\d+)\s+days?",
            "round-trip route and dates",
        )
        scope = {
            "capability": "ROUND_TRIP_PUBLIC_SEARCH",
            "trip_type": "Round Trip",
            "origin_code": match.group(1).upper(),
            "destination_code": match.group(2).upper(),
            "departure_offset_days": int(match.group(3)),
            "return_offset_days": int(match.group(4)),
            "passengers": {"adults": 1, "children": 0, "infants": 0},
            "travel_class": "Economy",
            "submit_search": True,
            "passenger_scope": "Story traveller-count checks excluded; default form values only.",
        }
    elif story_id == "KEY-3":
        match = require_match(
            r"\bOne Way,\s*([A-Z]{3})\s+to\s+([A-Z]{3}),\s*departure offsets?\s*\+?(\d+)",
            "route and departure offset",
        )
        counts = require_match(
            r"\b(\d+)\s+adults?,\s*(\d+)\s+child(?:ren)?,\s*(\d+)\s+infants?",
            "approved traveller counts",
        )
        travel_class = require_match(r"\b(Business|Economy)\b", "cabin class").group(1)
        scope = {
            "capability": "TRAVELLER_COUNT_AND_CLASS_PUBLIC_SEARCH",
            "trip_type": "One Way",
            "origin_code": match.group(1).upper(),
            "destination_code": match.group(2).upper(),
            "departure_offset_days": int(match.group(3)),
            "return_offset_days": None,
            "passengers": {
                "adults": int(counts.group(1)),
                "children": int(counts.group(2)),
                "infants": int(counts.group(3)),
            },
            "travel_class": travel_class,
            "submit_search": True,
            "passenger_scope": "Count selectors and displayed totals only; no passenger details.",
        }
    elif story_id == "KEY-4":
        code = require_match(
            r"\b([A-Z]{3})\s+to\s+\1\b",
            "identical source and destination",
        ).group(1).upper()
        scope = {
            "capability": "IDENTICAL_ROUTE_VALIDATION",
            "trip_type": "One Way",
            "origin_code": code,
            "destination_code": code,
            "departure_offset_days": 3,
            "return_offset_days": None,
            "passengers": {"adults": 1, "children": 0, "infants": 0},
            "travel_class": "Economy",
            "submit_search": True,
        }
    elif story_id == "KEY-5":
        match = require_match(
            r"\b([A-Z]{3})\s+to\s+([A-Z]{3});\s*departure\s*\+?(\d+)\s+days?;\s*invalid return\s*\+?(\d+)\s+days?",
            "round-trip route and invalid return date",
        )
        scope = {
            "capability": "EARLIER_RETURN_DATE_VALIDATION",
            "trip_type": "Round Trip",
            "origin_code": match.group(1).upper(),
            "destination_code": match.group(2).upper(),
            "departure_offset_days": int(match.group(3)),
            "return_offset_days": int(match.group(4)),
            "passengers": {"adults": 1, "children": 0, "infants": 0},
            "travel_class": "Economy",
            "submit_search": True,
        }
    elif story_id == "KEY-6":
        match = require_match(
            r"\bOne Way;\s*([A-Z]{3})\s+to\s+([A-Z]{3});\s*departure\s*\+?(\d+)\s+days?\b",
            "one-way Results-page route and departure offset",
        )
        scope = {
            "capability": "RESULTS_PAGE_SEARCH_PREFLIGHT",
            "trip_type": "One Way",
            "origin_code": match.group(1).upper(),
            "destination_code": match.group(2).upper(),
            "departure_offset_days": int(match.group(3)),
            "return_offset_days": None,
            "passengers": {"adults": 1, "children": 0, "infants": 0},
            "travel_class": "Economy",
            "submit_search": True,
            "coverage_scope": (
                "Public search and Results-page terminal-state preflight only."
            ),
            "not_validated": [
                "results filters",
                "price sorting",
                "flight and fare selection",
                "login popup",
                "evidence-store persistence",
            ],
        }
    else:
        raise ValueError(f"No live public capability is defined for {story_id}.")

    for field in ("origin_code", "destination_code"):
        if scope[field] not in _AIRPORTS:
            raise ValueError(f"{story_id} live scope has unsupported airport code {scope[field]}.")
    scope["origin_city"] = _AIRPORTS[scope["origin_code"]]
    scope["destination_city"] = _AIRPORTS[scope["destination_code"]]
    if scope["capability"] not in {"IDENTICAL_ROUTE_VALIDATION"} and (
        scope["origin_code"] == scope["destination_code"]
    ):
        raise ValueError(f"{story_id} live scope requires different airports.")
    if scope["return_offset_days"] is not None and (
        scope["return_offset_days"] <= scope["departure_offset_days"]
        and story_id != "KEY-5"
    ):
        raise ValueError(f"{story_id} live scope has an invalid return date.")
    return scope


def _evaluate_story_live_cases(
    run: dict[str, Any], scope: dict[str, Any]
) -> list[dict[str, Any]]:
    story_id = str(run.get("story_id") or "")
    patterns = {
        "KEY-1": r"valid one-way flight search",
        "KEY-2": r"valid round-trip flight search",
        "KEY-3": r"configure traveller counts and travel class",
        "KEY-4": r"reject a search with identical source and destination",
        "KEY-5": r"reject a return date earlier than departure",
        "KEY-6": r"apply available results filters and verify matching cards",
        "KEY-7": r"valid one-way flight search",
    }
    pattern = patterns.get(story_id)
    if pattern is None:
        return []
    evaluated = []
    for case in run.get("cases", []):
        title = str(case.get("title") or "")
        matched = re.search(pattern, title, re.IGNORECASE) is not None
        steps = case.get("steps") if isinstance(case.get("steps"), list) else []
        actions = " ".join(
            str(step.get("action") or "") for step in steps if isinstance(step, dict)
        )
        observations = " ".join(
            str(step.get("expected_observation") or "")
            for step in steps if isinstance(step, dict)
        )
        reasons = []
        if not matched:
            reasons.append("CASE_CAPABILITY_MISMATCH")
        if case.get("status") != "Ready":
            reasons.append("CASE_NOT_READY")
        if case.get("automation_candidate") is not True:
            reasons.append("NOT_MARKED_AUTOMATION_CANDIDATE")
        if not case.get("id"):
            reasons.append("TEST_CASE_ID_MISSING")
        if not steps or not actions.strip() or not observations.strip():
            reasons.append("TEST_STEPS_OR_OBSERVATIONS_MISSING")
        evaluated.append({
            "test_case_id": str(case.get("id") or ""),
            "title": title,
            "eligible": matched and not reasons,
            "rejection_reasons": reasons,
            "capability": scope["capability"],
            "evidence_classification": "LIVE",
            "locator_verification": "FRESH_LIVE_PREFLIGHT_REQUIRED",
            "coverage_scope": scope.get("coverage_scope"),
            "not_validated": scope.get("not_validated", []),
        })
    return evaluated


def negative_source_datasets(run: dict[str, Any]) -> list[dict[str, Any]]:
    source = run.get("source_issue") or {}
    raw = str(source.get("raw_description") or source.get("description") or "")
    items = []
    if run.get("story_id") == "KEY-4":
        for match in re.finditer(r"\b([A-Z]{3})\s+to\s+\1\s*\((identical_route_[A-Za-z0-9_]+)\)", raw, re.I):
            code = match.group(1).upper()
            items.append({"dataset": match.group(2), "origin_code": code, "destination_code": code,
                          "departure_offset_days": 3, "return_offset_days": None,
                          "date_policy": "Existing safe relative-date setup (+3 days); KEY-4 specifies airport pairs only."})
    elif run.get("story_id") == "KEY-5":
        pattern = r"(?m)^\s*(date_validation_[A-Za-z0-9_]+)\s*:\s*([A-Z]{3})\s+to\s+([A-Z]{3});\s*departure\s*\+?(\d+)\s+days?;\s*invalid return\s*\+?(\d+)\s+days?;\s*same-day boundary\s*\+?(\d+)\s+days?\.\s*$"
        for match in re.finditer(pattern, raw, re.I):
            items.append({"dataset": match.group(1), "origin_code": match.group(2).upper(), "destination_code": match.group(3).upper(),
                          "departure_offset_days": int(match.group(4)), "return_offset_days": int(match.group(5)),
                          "same_day_offset_days": int(match.group(6)), "date_policy": "JIRA_DATASET"})
    return items


def _selected_negative_scope(run: dict[str, Any], scope: dict[str, Any], dataset: str) -> dict[str, Any]:
    matches = [item for item in negative_source_datasets(run) if item["dataset"] == dataset]
    if len(matches) != 1:
        raise ValueError("Choose one unambiguous KEY-4/KEY-5 negative dataset from the saved source.")
    item = matches[0]
    origin, destination = item["origin_code"], item["destination_code"]
    if origin not in _AIRPORTS or destination not in _AIRPORTS:
        raise ValueError("Negative source dataset contains an unsupported airport.")
    if run["story_id"] == "KEY-5" and (
        origin == destination or not 0 < item["return_offset_days"] < item["departure_offset_days"]
        or item["same_day_offset_days"] != item["departure_offset_days"]
    ):
        raise ValueError("KEY-5 requires different airports, a future earlier-return offset, and an explicit equal-day boundary.")
    return {**scope, **item, "source_dataset": dataset, "origin_city": _AIRPORTS[origin], "destination_city": _AIRPORTS[destination]}


def key2_prebooking_datasets(run: dict[str, Any]) -> list[str]:
    source = run.get("source_issue") or {}
    raw = str(source.get("raw_description") or source.get("description") or "")
    if run.get("story_id") != "KEY-2":
        return []
    return list(dict.fromkeys(re.findall(r"(?m)^\s*(round_[A-Za-z0-9_]+)\s*:\s*[A-Z]{3}\s+to\s+[A-Z]{3}\s*;", raw)))


def prebooking_source_examples(run: dict[str, Any]) -> list[str]:
    if run.get("story_id") in {"KEY-1", "KEY-3"}:
        return [item["example"] for item in oneway_source_datasets(run)]
    return key2_prebooking_datasets(run)


def _approved_prebooking_scope(
    run: dict[str, Any], scope: dict[str, Any], reviewer: str, *,
    dataset: str = "", approve_first_available: bool = False,
) -> dict[str, Any]:
    source = run.get("source_issue") or {}
    raw = str(source.get("raw_description") or source.get("description") or "")
    roundtrip = run.get("story_id") == "KEY-2" and scope["trip_type"] == "Round Trip"
    oneway_examples = oneway_source_datasets(run)
    selected_oneway = None
    if oneway_examples:
        selected_oneway = next((item for item in oneway_examples if item["example"] == (dataset or oneway_examples[0]["example"])), None)
        if selected_oneway is None:
            raise ValueError("Choose an explicit one-way example from the saved source; arbitrary routes/offsets are not allowed.")
        origin, destination = selected_oneway["origin_code"], selected_oneway["destination_code"]
        if origin not in _AIRPORTS or destination not in _AIRPORTS or origin == destination:
            raise ValueError("Source one-way examples require different supported airports.")
        scope.update(selected_oneway)
        scope.update(source_dataset=selected_oneway["dataset"], source_example=selected_oneway["example"],
                     check_results_filters=False,
                     origin_city=_AIRPORTS[origin], destination_city=_AIRPORTS[destination],
                     passenger_scope="Source-defined count selectors and arithmetic total; no personal details.")
    elif run.get("story_id") == "KEY-3":
        raise ValueError("KEY-3 pre-booking requires complete named source traveller examples.")
    if dataset and selected_oneway is None:
        if not roundtrip or dataset not in key2_prebooking_datasets(run):
            raise ValueError("Choose a named KEY-2 dataset present in the saved Jira source.")
        lines = re.findall(rf"(?m)^\s*{re.escape(dataset)}\s*:\s*([^\n]+)$", raw)
        if len(lines) != 1:
            raise ValueError("Selected KEY-2 dataset is ambiguous in the source.")
        raw = lines[0].strip()
        route_data = re.match(r"([A-Z]{3})\s+to\s+([A-Z]{3})\s*;\s*departure\s*\+?(\d+)\s+days?\s*;\s*return\s*\+?(\d+)\s+days?", raw, re.I)
        if not route_data:
            raise ValueError("Selected KEY-2 dataset has no explicit round-trip route/date offsets.")
        origin, destination = route_data.group(1).upper(), route_data.group(2).upper()
        if origin not in _AIRPORTS or destination not in _AIRPORTS or origin == destination:
            raise ValueError("Selected KEY-2 dataset must use different supported airports.")
        scope.update(origin_code=origin, destination_code=destination, origin_city=_AIRPORTS[origin],
                     destination_city=_AIRPORTS[destination], departure_offset_days=int(route_data.group(3)),
                     return_offset_days=int(route_data.group(4)), source_dataset=dataset,
                     source_dataset_text=raw)
    if not roundtrip and (run.get("story_id") not in {"KEY-1", "KEY-3", "KEY-6", "KEY-7"} or scope["trip_type"] != "One Way"):
        raise ValueError("Approved pre-booking supports one-way KEY-1/3/6/7 and source-backed round-trip KEY-2 only.")
    route = rf"\b{re.escape(scope['origin_code'])}\s+to\s+{re.escape(scope['destination_code'])}"
    if roundtrip:
        match = re.search(route + rf"\s*;\s*departure\s*\+?{scope['departure_offset_days']}\s+days?\s*;\s*return\s*\+?{scope['return_offset_days']}\s+days?\s*;\s*(\d+)\s+adults?,\s*(\d+)\s+child(?:ren)?,\s*(\d+)\s+infants?\s*;\s*(Economy|Business|Premium Economy)(?:\s+with\s+(Economy|Business|Premium Economy)\s+fallback)?(?:\s*;\s*no fallback specified)?(?:\s*;\s*(FIRST_AVAILABLE))?\s*\.", raw, re.I)
        if not match:
            raise ValueError("KEY-2 pre-booking requires explicit route/dates, traveller counts, cabin class and FIRST_AVAILABLE in the selected source dataset.")
        strategy_from_source = bool(match.group(6))
        if not strategy_from_source and (not dataset or approve_first_available is not True):
            raise ValueError("This dataset has no fare strategy. Explicitly approve FIRST_AVAILABLE as a test policy; it will not be attributed to Jira.")
        scope.update(fare_strategy_source="JIRA_DATASET" if strategy_from_source else "HUMAN_APPROVED_TEST_POLICY",
                     fare_strategy_policy_reviewer=reviewer if not strategy_from_source else "",
                     source_dataset=scope.get("source_dataset") or "FIRST_MATCHING_SOURCE_DATASET")
        counts = dict(zip(("adults", "children", "infants"), map(int, match.groups()[:3])))
        if counts["adults"] < 1 or scope["return_offset_days"] <= scope["departure_offset_days"]:
            raise ValueError("KEY-2 positive pre-booking scope requires an adult and a return date after departure.")
        scope.update(passengers=counts, travel_class=match.group(4).title(),
                     fallback_classes=[match.group(5).title()] if match.group(5) else [],
                     passenger_scope="Source-defined count selectors only; no personal details.")
    elif selected_oneway is None:
        match = re.search(route + rf"[^\n]*?departure(?:\s+offset)?\s*\+?{scope['departure_offset_days']}\s+days?\b([^\n.]*)", raw, re.I)
        explicit_lowest = next((str(item) for item in source.get("acceptance_criteria", [])
                                if re.search(r"\bselect\b.*\blowest available fare\b", str(item), re.I)), "")
        if not match or ("LOWEST_PRICE" not in match.group(1).upper() and not (run.get("story_id") == "KEY-7" and explicit_lowest)):
            raise ValueError("The selected source-backed route must explicitly specify LOWEST_PRICE for this pre-booking inspector.")
        scope["fare_strategy_source"] = "JIRA_DATASET" if "LOWEST_PRICE" in match.group(1).upper() else "JIRA_ACCEPTANCE_CRITERION"
        if scope["fare_strategy_source"] == "JIRA_ACCEPTANCE_CRITERION":
            scope["fare_strategy_source_text"] = explicit_lowest
        if run.get("story_id") == "KEY-6":
            source_name = re.search(r"\b(results_[A-Za-z0-9_]+)\s*:\s*One Way;\s*" + route, raw, re.I)
            if source_name:
                scope["source_dataset"] = source_name.group(1)
    scope.update({
        "prebooking_authorized": True, "prebooking_reviewer": reviewer,
        "fare_strategy": "FIRST_AVAILABLE" if roundtrip else selected_oneway["fare_strategy"] if selected_oneway else "LOWEST_PRICE",
        "coverage_scope": "Mapped search plus separately recorded public itinerary/fare/login-popup checks; no extra case passes are inferred." if roundtrip else "Mapped search plus separately recorded public results/filter/fare/login-popup checks; no extra case passes are inferred.",
        "not_validated": ["authentication", "passenger entry", "booking", "payment", "cancellation", "refund", "MySQL persistence"] + (["round-trip filters and sorting", "other source datasets"] if roundtrip else []),
    })
    if selected_oneway:
        scope["coverage_scope"] = "Source-scoped one-way form/Results values, flight/fare inspection and login popup; filters/sorting are not requested by KEY-1/KEY-3 criteria. No extra case passes inferred."
    if run.get("story_id") == "KEY-7":
        scope["search_wait_seconds"] = 90
    if run.get("story_id") in {"KEY-6", "KEY-7"}:
        scope["verify_fare_retention"] = True
        scope["coverage_scope"] = "Source-scoped Results, supported filters/sorting, dynamic flight/fare inspection and observable fare retention after login-popup closure; no extra independent case passes inferred."
        scope["not_validated"] = ["authentication", "passenger entry", "booking", "payment", "cancellation", "refund", "MySQL persistence"]
    return scope


def _prebooking_artifact_paths(directory: Path, case_id: str) -> dict[str, Path]:
    paths = {"public_prebooking_report": directory / "public-prebooking.json"}
    for key, suffix in {
        "live_results_details_screenshot": "results-details",
        "live_itinerary_selection_screenshot": "itinerary-selection",
        "live_onward_fares_screenshot": "onward-fares",
        "live_airline_filter_screenshot": "airline-filter",
        "live_price_filter_screenshot": "price-filter",
        "live_fares_screenshot": "fares",
        "live_fare_retention_screenshot": "fare-retention",
        "live_login_popup_screenshot": "login-popup",
        "live_results_restored_screenshot": "results-restored",
        "live_prebooking_failure_screenshot": "prebooking-failure",
    }.items():
        paths[key] = directory / f"{case_id}-{suffix}.png"
    return {key: path for key, path in paths.items() if path.is_file()}


def _run_agent4_live_validation(
    *,
    run_id: str,
    test_case_id: str,
    pytest_node: str,
    working: Path,
    validation_dir: Path,
    run_root: Path,
    expected_scope: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, bytes]]:
    validation_dir.mkdir(parents=True, exist_ok=True)
    environment = os.environ.copy()
    environment["AEROTEST_REPORT_DIR"] = str(validation_dir)
    environment["AEROTEST_RUN_ROOT"] = str(run_root)
    junit_path = validation_dir / "junit.xml"
    html_path = validation_dir / "pytest.html"
    execution = subprocess.run(
        [
            sys.executable, "-m", "pytest", "-q", pytest_node,
            f"--html={html_path}", "--self-contained-html",
            f"--junitxml={junit_path}",
        ],
        cwd=working,
        capture_output=True,
        text=True,
        timeout=360 if (expected_scope or {}).get("prebooking_authorized") else 180,
        env=environment,
    )
    console = execution.stdout + execution.stderr
    (validation_dir / "console-output.txt").write_text(console, encoding="utf-8")
    browser_path = validation_dir / "live-browser.json"
    browser = json.loads(browser_path.read_text(encoding="utf-8")) if browser_path.is_file() else {}
    preflight_path = validation_dir / "live-search-preflight.json"
    preflight = (
        json.loads(preflight_path.read_text(encoding="utf-8"))
        if preflight_path.is_file()
        else {}
    )
    junit_counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    if junit_path.is_file():
        junit_root = ET.parse(junit_path).getroot()
        suites = list(junit_root.iter("testsuite"))
        for key in junit_counts:
            junit_counts[key] = sum(int(suite.attrib.get(key, "0")) for suite in suites)

    screenshot_names = [
        f"{test_case_id}-search.png",
        f"{test_case_id}-results.png",
    ]
    prebooking_enabled = (expected_scope or {}).get("prebooking_authorized") is True
    prebooking = {}
    if prebooking_enabled:
        suffixes = (
            ("results-details", "itinerary-selection", "onward-fares", "fares", "login-popup", "results-restored")
            if (expected_scope or {}).get("trip_type") == "Round Trip" else
            ("results-details", "fares", "login-popup", "results-restored")
            if (expected_scope or {}).get("check_results_filters") is False else
            ("results-details", "airline-filter", "price-filter", "fares", "login-popup", "results-restored")
        )
        screenshot_names.extend(f"{test_case_id}-{suffix}.png" for suffix in suffixes)
        if (expected_scope or {}).get("verify_fare_retention") is True:
            screenshot_names.append(f"{test_case_id}-fare-retention.png")
        prebooking_path = validation_dir / "public-prebooking.json"
        if prebooking_path.is_file():
            value = json.loads(prebooking_path.read_text(encoding="utf-8"))
            prebooking = value if isinstance(value, dict) else {}
    screenshots = {
        name: (validation_dir / name).read_bytes()
        for name in screenshot_names
        if (validation_dir / name).is_file()
    }
    final_url = str(browser.get("url") or "")
    parsed_url = urlparse(final_url)
    query = parse_qs(parsed_url.query)
    expected_departure = (
        datetime.now().date()
        + timedelta(days=int((expected_scope or {}).get("departure_offset_days", 3)))
    ).isoformat()
    form = preflight.get("form") if isinstance(preflight.get("form"), dict) else {}
    counts = form.get("passengers") if isinstance(form.get("passengers"), dict) else {}
    search_inputs = (
        preflight.get("search_inputs")
        if isinstance(preflight.get("search_inputs"), dict)
        else {}
    )
    terminal_state = str(
        preflight.get("terminal_state") or browser.get("terminal_state") or ""
    )
    accepted_terminal_states = {
        "RESULTS_WITH_FLIGHT_CARDS",
        "NO_FLIGHTS",
        "SEARCH_ERROR",
    }
    capability = str((expected_scope or {}).get("capability") or "ONE_WAY_PUBLIC_SEARCH")
    expected_counts = (expected_scope or {}).get(
        "passengers", {"adults": 1, "children": 0, "infants": 0}
    )
    expected_trip = str((expected_scope or {}).get("trip_type") or "One Way")
    expected_class = str((expected_scope or {}).get("travel_class") or "Economy")
    allowed_classes = {expected_class, *((expected_scope or {}).get("fallback_classes") or [])}
    class_verified = form.get("travel_class") in allowed_classes
    if form.get("travel_class") != expected_class and class_verified:
        available = form.get("available_travel_classes")
        class_verified = isinstance(available, list) and expected_class not in available
    expected_origin = str((expected_scope or {}).get("origin_code") or "BOM")
    expected_destination = str((expected_scope or {}).get("destination_code") or "DEL")
    expected_return_offset = (expected_scope or {}).get("return_offset_days")
    expected_return = (
        (datetime.now().date() + timedelta(days=int(expected_return_offset))).isoformat()
        if expected_return_offset is not None
        else None
    )
    invalid_capabilities = {
        "IDENTICAL_ROUTE_VALIDATION",
        "EARLIER_RETURN_DATE_VALIDATION",
    }
    valid_terminal_states = {
        "RESULTS_WITH_FLIGHT_CARDS",
        "NO_FLIGHTS",
        "SEARCH_ERROR",
    }
    terminal_ok = (
        terminal_state in {
            "IDENTICAL_ROUTE_SELECTION_PREVENTED",
            "IDENTICAL_ROUTE_REJECTED",
        }
        if capability == "IDENTICAL_ROUTE_VALIDATION"
        else terminal_state == "EARLIER_RETURN_REJECTED"
        if capability == "EARLIER_RETURN_DATE_VALIDATION"
        else terminal_state in valid_terminal_states
    )
    scope_matches = (
        search_inputs.get("origin_code") == expected_origin
        and search_inputs.get("destination_code") == expected_destination
        and search_inputs.get("departure_offset_days")
        == (expected_scope or {}).get("departure_offset_days", 3)
        and search_inputs.get("departure_date") == expected_departure
        and (
            expected_return is None
            or search_inputs.get("return_date") == expected_return
            or capability == "EARLIER_RETURN_DATE_VALIDATION"
        )
    )
    if capability == "IDENTICAL_ROUTE_VALIDATION" and (
        terminal_state == "IDENTICAL_ROUTE_SELECTION_PREVENTED"
    ):
        scope_matches = (
            search_inputs.get("origin_code") == expected_origin
            and search_inputs.get("destination_code") == ""
            and search_inputs.get("departure_date") == expected_departure
        )
    checks = {
        "pytest_passed": execution.returncode == 0,
        "exactly_one_test_collected_and_run": junit_counts["tests"] == 1,
        "no_failures_errors_or_skips": not any(
            junit_counts[key] for key in ("failures", "errors", "skipped")
        ),
        "public_irctc_host": (
            parsed_url.scheme == "https"
            and parsed_url.hostname == "www.air.irctc.co.in"
        ),
        "fresh_live_locators_verified": (
            preflight.get("status") == "PASS"
            and all(preflight.get("locators", {}).get(name) for name in (
                "origin", "destination", "departure_date", "trip_type", "passengers"
            ))
        ),
        "safe_form_defaults_verified": (
            form.get("trip_type") == expected_trip
            and counts == expected_counts
            and class_verified
            and (
                capability != "TRAVELLER_COUNT_AND_CLASS_PUBLIC_SEARCH" and not (expected_scope or {}).get("prebooking_authorized")
                or form.get("displayed_total") == sum(int(value) for value in expected_counts.values())
            )
        ),
        "story_specific_form_scope_verified": (
            form.get("trip_type") == expected_trip
            and counts == expected_counts
            and class_verified
        ),
        "source_backed_search_scope_verified": scope_matches,
        "public_search_terminal_state_observed": (
            preflight.get("status") == "PASS" and terminal_ok
        ),
        "isolated_chrome_profile": browser.get("profile_type") == "TEMPORARY_ISOLATED",
        "public_search_submitted": (
            browser.get("public_search_submitted") is True
            if capability not in invalid_capabilities
            else browser.get("public_search_submitted") in {True, False}
        ),
        "pytest_html_report_exists": (
            (validation_dir / "pytest.html").is_file()
            and (validation_dir / "pytest.html").stat().st_size > 0
        ),
        "all_live_search_screenshots_captured": len(screenshots) == len(screenshot_names)
        and all(screenshots.values()),
    }
    blocked_prebooking = (
        prebooking_enabled and prebooking.get("status") in {"BLOCKED_NO_INVENTORY", "BLOCKED_SEARCH_ERROR", "BLOCKED_FARE_UNAVAILABLE", "BLOCKED_NO_FARES", "BLOCKED_FARE_CONTEXT", "BLOCKED_MISSING_CONTROLS", "BLOCKED_FARE_RETENTION_NOT_OBSERVABLE"}
        and execution.returncode == 0 and junit_counts == {"tests": 1, "failures": 0, "errors": 0, "skipped": 1}
    )
    if prebooking_enabled:
        checks["committed_route_before_prebooking"] = (
            f"({expected_origin})" in str(search_inputs.get("committed_origin_value") or "")
            and f"({expected_destination})" in str(search_inputs.get("committed_destination_value") or "")
        )
        required = (
            {"results_consistency", "onward_itinerary", "return_itinerary", "onward_fares", "return_fares", "login_popup", "popup_close_restores_results"}
            if expected_trip == "Round Trip" else
            {"results_consistency", "flight_details", "price_sort", "airline_filter", "stops_filter", "departure_filter", "arrival_filter", "price_filter", "flight_selection", "fare_cards", "fare_context", "login_popup", "popup_close_restores_results"}
        )
        if expected_trip == "One Way" and (expected_scope or {}).get("check_results_filters") is False:
            required -= {"price_sort", "airline_filter", "stops_filter", "departure_filter", "arrival_filter", "price_filter"}
        if (expected_scope or {}).get("verify_fare_retention") is True:
            required.add("fare_retention")
        observed = prebooking.get("checks") if isinstance(prebooking.get("checks"), dict) else {}
        declared = prebooking.get("screenshots") if isinstance(prebooking.get("screenshots"), dict) else {}
        checks["approved_prebooking_checks_verified"] = (
            prebooking.get("status") == "PASS"
            and prebooking.get("reviewer") == (expected_scope or {}).get("prebooking_reviewer")
            and required.issubset(observed)
            and all(isinstance(observed[name], dict) and (observed[name].get("status") == "PASS" or (name == "price_sort" and observed[name].get("status") == "NOT_SUPPORTED")) for name in required if name in observed)
            and all(prebooking.get(flag) is False for flag in (
                "credentials_entered", "passenger_details_entered", "authentication_submitted", "booking_submitted", "payment_submitted",
            ))
        )
        checks["prebooking_screenshot_checksums_verified"] = all(
            name in declared and declared[name] == _sha(screenshots.get(name, b""))
            for name in screenshot_names[2:]
        )
        if not prebooking:
            prebooking = {"status": "NOT_RECORDED", "error": "Pre-booking report was not produced; inspect the pytest output.", "reviewer": (expected_scope or {}).get("prebooking_reviewer")}
        prebooking["observed_status"] = prebooking.get("status", "NOT_RECORDED")
        prebooking["evidence_validation_status"] = "BLOCKED" if blocked_prebooking else "VERIFIED" if all(checks.values()) else "FAILED"
        if prebooking.get("status") == "PASS" and not all(checks.values()):
            prebooking["status"] = "INVALID_EVIDENCE"
            prebooking["error"] = "Live evidence validation failed: " + ", ".join(name for name, passed in checks.items() if not passed)
    report = {
        "run_id": run_id,
        "agent": "Agent 4",
        "validation_type": "FRESH_LIVE_STORY_SPECIFIC_VALIDATION",
        "evidence_classification": "LIVE",
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "test_case_id": test_case_id,
        "pytest_node_id": pytest_node,
        "status": "BLOCKED" if blocked_prebooking else "PASS" if all(checks.values()) else "FAIL",
        "public_prebooking": prebooking,
        "exit_code": execution.returncode,
        "junit": junit_counts,
        "checks": checks,
        "browser": browser,
        "search_outcome": terminal_state,
        "live_search_preflight": preflight,
        "screenshots": {name: _sha(data) for name, data in screenshots.items()},
        "capability": capability,
        "coverage_scope": (expected_scope or {}).get("coverage_scope"),
        "not_validated": (expected_scope or {}).get("not_validated", []),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "safety_boundary": (
            "Explicitly approved public itinerary/fare inspection and login popup open/close; no authentication, credentials, passenger entry or transactions."
            if prebooking_enabled else
            "Story-scoped public search/form validation only; KEY-3 uses traveller-count "
            "selectors without personal details; no fare details, login, credentials, "
            "booking, payment, cancellation, or refund."
        ),
    }
    report_path = validation_dir / "locator-validation.json"
    report_path.write_bytes(_json_bytes(report))
    artifacts = {
        f"evidence/agent4-live-validation/{name}": data
        for name, data in screenshots.items()
    }
    artifacts["manifests/agent4-live-validation.json"] = _json_bytes(report)
    if preflight_path.is_file():
        artifacts["manifests/live-search-preflight.json"] = preflight_path.read_bytes()
    if prebooking_enabled and (validation_dir / "public-prebooking.json").is_file():
        artifacts["manifests/public-prebooking.json"] = (validation_dir / "public-prebooking.json").read_bytes()
    return report, artifacts


def _build_files(story_id: str = "KEY-6", test_case_id: str = "KEY-6-TC-029") -> dict[str, bytes]:
    conftest = '''import json
import os
from pathlib import Path
import tempfile

import pytest
from selenium import webdriver
from selenium.webdriver.chrome.options import Options


def _status(run_root, step, terminal="", url="https://www.air.irctc.co.in/"):
    path = run_root / "agent4" / "live-browser-status.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "step": step,
        "terminal": terminal[-12000:],
        "current_url": url,
        "updated_at": __import__("datetime").datetime.now(__import__("datetime").timezone.utc).isoformat(timespec="seconds"),
    }, indent=2), encoding="utf-8")


@pytest.fixture
def live_driver(request):
    report_dir = Path(os.environ["AEROTEST_REPORT_DIR"])
    report_dir.mkdir(parents=True, exist_ok=True)
    run_root = Path(os.environ.get("AEROTEST_RUN_ROOT", report_dir.parents[1]))
    profile_dir = tempfile.TemporaryDirectory(prefix="aerotest-live-chrome-")
    options = Options()
    options.page_load_strategy = "eager"
    options.add_argument("--start-maximized")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument(f"--user-data-dir={profile_dir.name}")
    driver = None
    try:
        driver = webdriver.Chrome(options=options)
        driver.set_page_load_timeout(60)
        driver._aerotest_public_search_submitted = False
        _status(run_root, "Opening live IRCTC public homepage", url="https://www.air.irctc.co.in/")
        driver.get("https://www.air.irctc.co.in/")
        yield driver
    finally:
        try:
            if driver is not None:
                metadata = {
                    "page_status": "PUBLIC_PAGE_AVAILABLE",
                    "url": driver.current_url,
                    "title": driver.title,
                    "browser_name": "Chrome",
                    "browser_version": driver.capabilities.get("browserVersion", ""),
                    "profile_type": "TEMPORARY_ISOLATED",
                    "public_search_submitted": bool(
                        getattr(driver, "_aerotest_public_search_submitted", False)
                    ),
                    "terminal_state": getattr(driver, "_aerotest_search_outcome", ""),
                }
                (report_dir / "live-browser.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
                _status(run_root, "Live Selenium browser closed", terminal="Public search/results only; no fare details, Book Now, or login action", url=driver.current_url)
                driver.quit()
        finally:
            profile_dir.cleanup()
'''
    test_source = f'''import os
import re
from datetime import date, timedelta
from pathlib import Path
import pytest
from selenium.common.exceptions import (
    NoSuchElementException, StaleElementReferenceException, TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC


@pytest.mark.story("{story_id}")
@pytest.mark.live
@pytest.mark.test_case("{test_case_id}")
def test_live_public_search_results(live_driver):
    report_dir = Path(os.environ["AEROTEST_REPORT_DIR"])
    driver = live_driver
    wait = WebDriverWait(driver, 30)

    locators = {{
        "origin": (By.CSS_SELECTOR, 'input[placeholder="Origin"]'),
        "destination": (By.CSS_SELECTOR, 'input[placeholder="Destination"]'),
        "departure_date": (By.ID, "originDate"),
        "trip_type": (By.ID, "One-Way"),
        "passengers": (By.ID, "noOfpaxEtc"),
    }}
    for locator in locators.values():
        wait.until(EC.presence_of_element_located(locator))
    one_way = wait.until(EC.presence_of_element_located(locators["trip_type"]))
    assert one_way.is_selected(), "The live form is not set to One Way."

    passenger_field = wait.until(EC.visibility_of_element_located(locators["passengers"]))
    passenger_placeholder = passenger_field.get_attribute("placeholder") or ""
    assert "1 Traveller(s)" in passenger_placeholder and "Economy" in passenger_placeholder, (
        "The live form defaults differ from the approved one-adult Economy search."
    )
    passenger_field.click()
    passenger_counts = wait.until(lambda d: d.execute_script("""
      const groups = Array.from(document.querySelectorAll(".room_guest-wrap-in"))
        .filter(group => group.getClientRects().length > 0);
      if (groups.length < 3) return null;
      return Object.fromEntries(groups.map(group => {{
        const label = (group.querySelector("span")?.innerText || "").trim().toLowerCase();
        const count = (group.querySelector(".years-wrap span")?.innerText || "").trim();
        return [label, Number(count)];
      }}));
    """))
    assert passenger_counts == {{"adult": 1, "child": 0, "infant": 0}}, (
        f"Unexpected live passenger defaults: {{passenger_counts}}"
    )

    def select_city(input_locator, city, code):
        field = wait.until(EC.visibility_of_element_located(input_locator))
        field.clear()
        field.send_keys(city)
        option_locator = (
            By.XPATH,
            "//li[contains(@class,'ui-menu-item') and contains(., '"
            + city + " (" + code + ")')]",
        )

        def visible_option(current_driver):
            try:
                for option in current_driver.find_elements(*option_locator):
                    if option.is_displayed() and option.is_enabled():
                        return option
            except StaleElementReferenceException:
                return False
            return False

        option = wait.until(visible_option)
        selected_label = option.text
        option.click()
        return selected_label

    origin_option = select_city(locators["origin"], "Mumbai", "BOM")
    destination_option = select_city(locators["destination"], "New Delhi", "DEL")
    origin_value = wait.until(
        EC.visibility_of_element_located(locators["origin"])
    ).get_attribute("value") or ""
    destination_value = wait.until(
        EC.visibility_of_element_located(locators["destination"])
    ).get_attribute("value") or ""
    assert "(BOM)" in origin_option and "(BOM)" in origin_value, (
        "Selected origin is not BOM."
    )
    assert "(DEL)" in destination_option and "(DEL)" in destination_value, (
        "Selected destination is not DEL."
    )

    departure_date = date.today() + timedelta(days=3)
    departure_field = wait.until(EC.element_to_be_clickable(locators["departure_date"]))
    departure_field.click()
    month = departure_date.strftime("%B")
    year = str(departure_date.year)

    def visible_datepicker(current_driver):
        try:
            for calendar in current_driver.find_elements(
                By.CSS_SELECTOR, ".datepicker.datepicker-dropdown"
            ):
                if calendar.is_displayed():
                    return calendar
        except StaleElementReferenceException:
            return False
        return False

    calendar = wait.until(visible_datepicker)
    target_month_row = calendar.find_element(
        By.XPATH,
        ".//div[contains(@class,'date-table-right')]//tr[.//span"
        "[contains(@class,'ML-Month') and normalize-space()='" + month
        + "'] and .//sub[normalize-space()='" + year + "']]",
    )
    if "active" not in (target_month_row.get_attribute("class") or "").split():
        target_month_row.click()
        calendar = wait.until(visible_datepicker)

    def selectable_departure_day(current_driver):
        try:
            for day_span in calendar.find_elements(
                By.XPATH,
                ".//div[contains(@class,'datepicker-days')]//td"
                "[contains(@class,'date')]/span",
            ):
                text = (day_span.get_attribute("innerText") or "").splitlines()
                if (
                    text
                    and text[0].strip() == str(departure_date.day)
                    and "dimmed" not in (day_span.get_attribute("class") or "").split()
                    and day_span.is_displayed()
                ):
                    return day_span
        except StaleElementReferenceException:
            return False
        return False

    wait.until(selectable_departure_day).click()
    expected_departure = departure_date.isoformat()
    assert departure_field.get_attribute("value") == departure_date.strftime("%d-%m-%Y"), (
        "The live departure date did not match the source-backed +3-day date."
    )

    preflight = {{
        "status": "PASS",
        "locators": {{name: True for name in locators}},
        "form": {{
            "trip_type": "One Way",
            "passengers": {{"adults": 1, "children": 0, "infants": 0}},
            "travel_class": "Economy",
            "passenger_placeholder": passenger_placeholder,
        }},
        "search_inputs": {{
            "origin": origin_value,
            "origin_code": "BOM",
            "origin_option": origin_option,
            "destination": destination_value,
            "destination_code": "DEL",
            "destination_option": destination_option,
            "departure_offset_days": 3,
            "departure_date": expected_departure,
            "departure_date_display": departure_field.get_attribute("value"),
        }},
        "terminal_state": "",
    }}
    (report_dir / "live-search-preflight.json").write_text(
        __import__("json").dumps(preflight, indent=2), encoding="utf-8"
    )

    screenshot = report_dir / "{test_case_id}-search.png"
    driver.save_screenshot(str(screenshot))
    search_button = wait.until(EC.element_to_be_clickable(
        (By.XPATH, "//button[normalize-space(.)='Search']")
    ))
    search_button.click()
    driver._aerotest_public_search_submitted = True

    no_flight_patterns = (
        "no flights", "no flight found", "no flights found",
        "no results found", "no result found",
    )
    error_patterns = (
        "unable to search", "search failed", "please select",
        "something went wrong", "invalid search",
    )

    def observed_terminal(current_driver):
        page_text = current_driver.find_element(By.TAG_NAME, "body").text
        normalized_text = re.sub(r"\\s+", " ", page_text).casefold()
        if "onewaytrip" in current_driver.current_url.casefold():
            if "view prices" in normalized_text or "view fares" in normalized_text:
                return "RESULTS_WITH_FLIGHT_CARDS"
            if any(pattern in normalized_text for pattern in no_flight_patterns):
                return "NO_FLIGHTS"
        alerts = current_driver.find_elements(
            By.CSS_SELECTOR,
            "[role='alert'], .alert-danger, .error-message, .invalid-feedback",
        )
        if any(alert.is_displayed() and alert.text.strip() for alert in alerts):
            return "SEARCH_ERROR"
        if any(pattern in normalized_text for pattern in error_patterns):
            return "SEARCH_ERROR"
        return False

    try:
        terminal_state = wait.until(observed_terminal)
    except TimeoutException:
        preflight["status"] = "FAIL"
        preflight["terminal_state"] = "UNRECOGNIZED"
        preflight["terminal_page_text"] = driver.find_element(By.TAG_NAME, "body").text[:4000]
        (report_dir / "live-search-preflight.json").write_text(
            __import__("json").dumps(preflight, indent=2), encoding="utf-8"
        )
        driver.save_screenshot(str(report_dir / "{test_case_id}-results.png"))
        raise AssertionError(
            "The public search did not produce flight cards, a no-flights state, "
            "or a visible search error."
        ) from None
    preflight["terminal_state"] = terminal_state
    (report_dir / "live-search-preflight.json").write_text(
        __import__("json").dumps(preflight, indent=2), encoding="utf-8"
    )
    driver._aerotest_search_outcome = terminal_state
    driver.save_screenshot(str(report_dir / "{test_case_id}-results.png"))
'''
    pytest_ini = '''[pytest]
addopts = --strict-markers
markers =
    story(name): owning Jira story
    live: live public-site execution
    test_case(case_id): mapped test case
python_files = test_*.py
pythonpath = src
'''
    return {
        "conftest.py": conftest.encode(),
        "pytest.ini": pytest_ini.encode(),
        "tests/test_live_irctc.py": test_source.encode(),
        "README_EXECUTION.md": b"Live IRCTC public search/results only. The test stops before fare details, Book Now, or login. No credentials, passenger, booking, payment, cancellation, or refund action is performed.\n",
        "requirements.txt": b"selenium==4.53.0\npytest==9.2.0\npytest-html==4.2.0\npytest-metadata==3.1.1\n",
    }


def _build_story_live_files(
    story_id: str, test_case_id: str, scope: dict[str, Any]
) -> dict[str, bytes]:
    files = _build_files(story_id, test_case_id)
    test_source = r'''import json
import os
import re
from datetime import date, timedelta
from pathlib import Path
import pytest
from selenium.common.exceptions import (
    ElementClickInterceptedException, NoSuchElementException, StaleElementReferenceException, TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import Select, WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

REPORT_DIR = Path(os.environ.get(
    "AEROTEST_REPORT_DIR", Path(__file__).parents[1] / "reports"
))
SCOPE = json.loads((Path(__file__).parents[1] / "live-scope.json").read_text(encoding="utf-8"))


def _write_preflight(data):
    (REPORT_DIR / "live-search-preflight.json").write_text(
        json.dumps(data, indent=2), encoding="utf-8"
    )


def _select_city(driver, wait, field_id, city, code, timeout=15):
    field = wait.until(EC.visibility_of_element_located((By.ID, field_id)))
    field.clear()
    field.send_keys(city)
    locator = (
        By.XPATH,
        "//li[contains(@class,'ui-menu-item') and contains(., '"
        + "(" + code + ")')]",
    )

    def option_or_prevented(current_driver):
        try:
            for option in current_driver.find_elements(*locator):
                if option.is_displayed() and option.is_enabled():
                    return option
        except StaleElementReferenceException:
            return False
        return False

    try:
        option = WebDriverWait(driver, timeout).until(option_or_prevented)
    except TimeoutException:
        alternatives = [
            item for item in driver.find_elements(By.CSS_SELECTOR, "li.ui-menu-item")
            if item.is_displayed() and item.is_enabled()
        ]
        if alternatives:
            return {
                "selected": False,
                "prevented": True,
                "value": field.get_attribute("value") or "",
                "alternatives": [item.text for item in alternatives],
            }
        raise AssertionError(f"Autocomplete returned no options for airport {code}.") from None
    label = option.text
    option.click()
    value = wait.until(EC.visibility_of_element_located((By.ID, field_id))).get_attribute("value") or ""
    if f"({code})" not in label or f"({code})" not in value:
        raise AssertionError(f"Autocomplete did not commit requested airport {code}.")
    return {"selected": True, "prevented": False, "value": value}


def _ensure_route_committed(driver, wait):
    fields = (("stationFrom", "origin"), ("stationTo", "destination"))
    for _ in range(2):
        for field_id, prefix in fields:
            code = SCOPE[prefix + "_code"]
            value = driver.find_element(By.ID, field_id).get_attribute("value") or ""
            if "(" + code + ")" not in value:
                selection = _select_city(driver, wait, field_id, SCOPE[prefix + "_city"], code)
                if not selection["selected"]:
                    raise AssertionError("Source-backed airport could not be committed before Search.")
        values = {prefix: driver.find_element(By.ID, field_id).get_attribute("value") or "" for field_id, prefix in fields}
        if all("(" + SCOPE[prefix + "_code"] + ")" in values[prefix] for _, prefix in fields):
            return values
    raise AssertionError("Source-backed route did not remain committed before Search.")


def _set_date(driver, wait, field_id, offset):
    target = date.today() + timedelta(days=offset)
    field = wait.until(EC.element_to_be_clickable((By.ID, field_id)))
    field.click()

    def visible_calendar(current_driver):
        for calendar in current_driver.find_elements(
            By.CSS_SELECTOR, ".datepicker.datepicker-dropdown"
        ):
            if calendar.is_displayed():
                return calendar
        return False

    calendar = wait.until(visible_calendar)
    month = target.strftime("%B")
    year = str(target.year)
    month_row = calendar.find_element(
        By.XPATH,
        ".//div[contains(@class,'date-table-right')]//tr[.//span"
        "[contains(@class,'ML-Month') and normalize-space()='" + month
        + "'] and .//sub[normalize-space()='" + year + "']]",
    )
    if "active" not in (month_row.get_attribute("class") or "").split():
        month_row.click()
        calendar = wait.until(visible_calendar)
    day = wait.until(lambda current_driver: next((
        item for item in calendar.find_elements(
            By.XPATH, ".//div[contains(@class,'datepicker-days')]//td"
            "[contains(@class,'date')]/span"
        )
        if (item.get_attribute("innerText") or "").splitlines()
        and (item.get_attribute("innerText") or "").splitlines()[0].strip() == str(target.day)
        and "dimmed" not in (item.get_attribute("class") or "").split()
        and item.is_displayed()
    ), False))
    day.click()
    value = wait.until(EC.visibility_of_element_located((By.ID, field_id))).get_attribute("value") or ""
    if value != target.strftime("%d-%m-%Y"):
        raise AssertionError(f"{field_id} did not retain the source-backed date.")
    return target


def _read_counts(driver, wait):
    field = wait.until(EC.visibility_of_element_located((By.ID, "noOfpaxEtc")))
    groups = driver.find_elements(By.CSS_SELECTOR, ".room_guest-wrap-in")
    if not any(group.is_displayed() for group in groups):
        field.click()
    counts = wait.until(lambda current_driver: current_driver.execute_script("""
      const groups = Array.from(document.querySelectorAll(".room_guest-wrap-in"))
        .filter(group => group.getClientRects().length > 0);
      if (groups.length < 3) return null;
      return Object.fromEntries(groups.map(group => {
        const label = (group.querySelector("span")?.innerText || "").trim().toLowerCase();
        const count = (group.querySelector(".years-wrap span")?.innerText || "").trim();
        return [label, Number(count)];
      }));
    """))
    return counts


def _set_counts(driver, wait, expected):
    actual = _read_counts(driver, wait)
    groups = [
        group for group in driver.find_elements(By.CSS_SELECTOR, ".room_guest-wrap-in")
        if group.is_displayed()
    ]
    for index, name in enumerate(("adults", "children", "infants")):
        target = int(expected[name])
        current = int(actual[{"adults": "adult", "children": "child", "infants": "infant"}[name]])
        while current != target:
            previous = current
            control = groups[index].find_elements(By.CSS_SELECTOR, ".years-wrap a")[
                1 if current < target else 0
            ]
            control.click()
            actual = _read_counts(driver, wait)
            current = int(
                actual[{"adults": "adult", "children": "child", "infants": "infant"}[name]]
            )
            if current == previous:
                raise AssertionError(f"The {name} traveller selector did not change its value.")
            groups = [
                group for group in driver.find_elements(By.CSS_SELECTOR, ".room_guest-wrap-in")
                if group.is_displayed()
            ]
        actual = _read_counts(driver, wait)
        groups = [
            group for group in driver.find_elements(By.CSS_SELECTOR, ".room_guest-wrap-in")
            if group.is_displayed()
        ]
    normalized = {
        "adults": int(actual["adult"]),
        "children": int(actual["child"]),
        "infants": int(actual["infant"]),
    }
    if normalized != {key: int(value) for key, value in expected.items()}:
        raise AssertionError(f"Traveller selector values differ from supplied counts: {normalized}")
    displayed_total = sum(normalized.values())
    field = driver.find_element(By.ID, "noOfpaxEtc")
    displayed_value = field.get_attribute("value") or field.get_attribute("placeholder") or ""
    if not re.search(rf"\b{displayed_total}\s+Traveller\(s\)", displayed_value):
        raise AssertionError("Displayed traveller total does not equal the selected counts.")
    return normalized, displayed_total


def _choose_cabin_class(preferred, fallbacks, available):
    chosen = next((name for name in [preferred, *fallbacks] if name in available), None)
    if chosen is None:
        raise AssertionError("No source-approved cabin class is selectable.")
    return chosen


def _observe_search(driver, wait):
    if SCOPE.get("story_id") == "KEY-7" and SCOPE.get("prebooking_authorized") is True:
        wait = WebDriverWait(driver, 90)
    no_flight_patterns = ("no flights", "no flight found", "no flights found", "no results found")
    error_patterns = (
        "unable to search", "search failed", "please select", "something went wrong",
        "invalid search", "please enter different from and to city",
    )

    def terminal(current_driver):
        text = re.sub(r"\s+", " ", current_driver.find_element(By.TAG_NAME, "body").text).casefold()
        if "trip" in current_driver.current_url.casefold():
            if "view prices" in text or "view fares" in text:
                return "RESULTS_WITH_FLIGHT_CARDS"
            if (
                all(label in text for label in ("airline", "departure", "arrival", "price"))
                and re.search(r"\b(?:AI|6E|QP|IX)-\d{2,4}\b", text, re.IGNORECASE)
            ):
                return "RESULTS_WITH_FLIGHT_CARDS"
        if any(term in text for term in no_flight_patterns):
            return "NO_FLIGHTS"
        alerts = current_driver.find_elements(
            By.CSS_SELECTOR, "[role='alert'], .alert-danger, .error-message, .invalid-feedback"
        )
        if any(item.is_displayed() and item.text.strip() for item in alerts):
            return "SEARCH_ERROR"
        if any(term in text for term in error_patterns):
            return "SEARCH_ERROR"
        return False

    try:
        return wait.until(terminal)
    except TimeoutException:
        return "UNRECOGNIZED"


def _fail_unrecognized_terminal(driver, preflight, report_dir):
    preflight.update({
        "status": "FAIL",
        "terminal_url": driver.current_url,
        "terminal_page_text": driver.find_element(By.TAG_NAME, "body").text[:5000],
    })
    _write_preflight(preflight)
    driver.save_screenshot(str(report_dir / (SCOPE["test_case_id"] + "-results.png")))
    raise AssertionError(
        "Public form did not show flight cards, a no-flights state, or a visible search error."
    )


@pytest.mark.story(SCOPE["story_id"])
@pytest.mark.live
@pytest.mark.test_case(SCOPE["test_case_id"])
def test_story_specific_live_public_behavior(live_driver):
    driver = live_driver
    wait = WebDriverWait(driver, 30)
    report_dir = REPORT_DIR
    capability = SCOPE["capability"]
    locators = {
        "origin": (By.ID, "stationFrom"),
        "destination": (By.ID, "stationTo"),
        "departure_date": (By.ID, "originDate"),
        "return_date": (By.ID, "returnDate"),
        "trip_type": (By.ID, "Round-Trip" if SCOPE["trip_type"] == "Round Trip" else "One-Way"),
        "passengers": (By.ID, "noOfpaxEtc"),
    }
    for locator in locators.values():
        wait.until(EC.presence_of_element_located(locator))

    _write_preflight({
        "status": "IN_PROGRESS",
        "capability": capability,
        "locators": {name: True for name in locators},
        "terminal_state": "",
    })
    driver.save_screenshot(str(report_dir / (SCOPE["test_case_id"] + "-search.png")))

    trip_label = (
        By.CSS_SELECTOR,
        "label[for='" + ("Round-Trip" if SCOPE["trip_type"] == "Round Trip" else "One-Way") + "']",
    )
    trip = wait.until(EC.presence_of_element_located(locators["trip_type"]))
    if not trip.is_selected():
        for attempt in range(3):
            label = wait.until(EC.visibility_of_element_located(trip_label))
            driver.execute_script(
                "arguments[0].scrollIntoView({block: 'center', inline: 'nearest'});",
                label,
            )
            try:
                wait.until(EC.element_to_be_clickable(trip_label)).click()
            except ElementClickInterceptedException:
                if attempt == 2 and not trip.is_selected():
                    raise
            if trip.is_selected():
                break
        if not trip.is_selected():
            raise AssertionError(f"Unable to select {SCOPE['trip_type']} mode.")
        wait.until(lambda current_driver: current_driver.find_element(
            *locators["trip_type"]
        ).is_selected())
    origin = _select_city(driver, wait, "stationFrom", SCOPE["origin_city"], SCOPE["origin_code"])
    destination = _select_city(
        driver, wait, "stationTo", SCOPE["destination_city"], SCOPE["destination_code"],
        timeout=4 if capability == "IDENTICAL_ROUTE_VALIDATION" else 15,
    )
    if capability != "IDENTICAL_ROUTE_VALIDATION" and (
        not origin["selected"] or not destination["selected"]
    ):
        raise AssertionError("The live form did not commit the source-backed route.")
    departure = _set_date(driver, wait, "originDate", SCOPE["departure_offset_days"])
    return_date = None
    if SCOPE["return_offset_days"] is not None and capability != "EARLIER_RETURN_DATE_VALIDATION":
        return_date = _set_date(driver, wait, "returnDate", SCOPE["return_offset_days"])

    passenger_counts = {"adults": 1, "children": 0, "infants": 0}
    displayed_total = 1
    travel_class = "Economy"
    available_travel_classes = []
    configure_party = capability == "TRAVELLER_COUNT_AND_CLASS_PUBLIC_SEARCH" or SCOPE.get("prebooking_authorized") is True
    if configure_party:
        passenger_counts, displayed_total = _set_counts(driver, wait, SCOPE["passengers"])
        class_select = Select(wait.until(EC.visibility_of_element_located(
            (By.CSS_SELECTOR, "#Traveller-Economy select")
        )))
        available_travel_classes = [option.text.strip() for option in class_select.options if option.is_enabled()]
        chosen_class = _choose_cabin_class(SCOPE["travel_class"], SCOPE.get("fallback_classes", []), available_travel_classes)
        class_select.select_by_visible_text(chosen_class)
        travel_class = class_select.first_selected_option.text.strip()
        if travel_class != chosen_class:
            raise AssertionError("Selected cabin class differs from the source-approved value.")
        driver.find_element(By.ID, "noOfpaxEtc").click()
        wait.until(lambda d: not any(e.is_displayed() for e in d.find_elements(By.CSS_SELECTOR, ".room_guest-wrap-in")))

    search_inputs = {
        "origin_code": SCOPE["origin_code"] if origin["selected"] else "",
        "destination_code": SCOPE["destination_code"] if destination["selected"] else "",
        "departure_offset_days": SCOPE["departure_offset_days"],
        "departure_date": departure.isoformat(),
        "return_offset_days": SCOPE["return_offset_days"],
        "return_date": return_date.isoformat() if return_date else "",
    }
    preflight = {
        "status": "PASS",
        "capability": capability,
        "locators": {name: True for name in locators},
        "form": {
            "trip_type": SCOPE["trip_type"],
            "passengers": passenger_counts,
            "displayed_total": displayed_total,
            "travel_class": travel_class,
            "available_travel_classes": available_travel_classes,
        },
        "search_inputs": search_inputs,
        "terminal_state": "",
        "public_search_submitted": False,
    }
    driver.save_screenshot(str(report_dir / (SCOPE["test_case_id"] + "-search.png")))

    if capability == "IDENTICAL_ROUTE_VALIDATION":
        if not origin["selected"]:
            raise AssertionError("Source airport autocomplete did not offer the supplied airport.")
        if destination["prevented"]:
            preflight["terminal_state"] = "IDENTICAL_ROUTE_SELECTION_PREVENTED"
        elif destination["selected"] and SCOPE["origin_code"] == SCOPE["destination_code"]:
            search_button = wait.until(EC.presence_of_element_located(
                (By.XPATH, "//button[normalize-space(.)='Search']")
            ))
            alerts = driver.find_elements(
                By.CSS_SELECTOR, "[role='alert'], .alert-danger, .error-message, .invalid-feedback"
            )
            if not search_button.is_enabled() or any(
                item.is_displayed() and item.text.strip() for item in alerts
            ):
                preflight["terminal_state"] = "IDENTICAL_ROUTE_REJECTED"
            else:
                search_button.click()
                preflight["public_search_submitted"] = True
                observed = _observe_search(driver, wait)
                if observed == "RESULTS_WITH_FLIGHT_CARDS":
                    raise AssertionError("Identical route produced valid flight results.")
                if observed not in {"NO_FLIGHTS", "SEARCH_ERROR"}:
                    _fail_unrecognized_terminal(driver, preflight, report_dir)
                preflight["terminal_state"] = "IDENTICAL_ROUTE_REJECTED"
        else:
            raise AssertionError("The live form neither prevented nor committed the identical route.")
    elif capability == "EARLIER_RETURN_DATE_VALIDATION":
        return_field = wait.until(EC.element_to_be_clickable(locators["return_date"]))
        return_field.click()
        calendar = wait.until(lambda current_driver: next((
            item for item in current_driver.find_elements(
                By.CSS_SELECTOR, ".datepicker.datepicker-dropdown"
            ) if item.is_displayed()
        ), False))
        invalid_date = date.today() + timedelta(days=SCOPE["return_offset_days"])
        earlier_day = next((
            item for item in calendar.find_elements(
                By.XPATH, ".//div[contains(@class,'datepicker-days')]//td/span"
            )
            if (item.get_attribute("innerText") or "").splitlines()
            and (item.get_attribute("innerText") or "").splitlines()[0].strip() == str(invalid_date.day)
            and "dimmed" not in (item.get_attribute("class") or "").split()
        ), None)
        day_cell_classes = (
            earlier_day.find_element(By.XPATH, "..").get_attribute("class") or ""
            if earlier_day is not None
            else ""
        )
        earlier_day_disabled = (
            earlier_day is None
            or not earlier_day.is_enabled()
            or "disabled" in day_cell_classes.split()
            or (earlier_day.get_attribute("aria-disabled") or "").casefold() == "true"
        )
        if earlier_day_disabled:
            preflight["terminal_state"] = "EARLIER_RETURN_REJECTED"
        else:
            earlier_day.click()
            selected_return = return_field.get_attribute("value") or ""
            if selected_return != invalid_date.strftime("%d-%m-%Y"):
                preflight["terminal_state"] = "EARLIER_RETURN_REJECTED"
            else:
                button = wait.until(EC.presence_of_element_located(
                    (By.XPATH, "//button[normalize-space(.)='Search']")
                ))
                if not button.is_enabled():
                    preflight["terminal_state"] = "EARLIER_RETURN_REJECTED"
                else:
                    button.click()
                    preflight["public_search_submitted"] = True
                    observed = _observe_search(driver, wait)
                    if observed == "RESULTS_WITH_FLIGHT_CARDS":
                        raise AssertionError("An earlier return date produced valid flight results.")
                    if observed not in {"NO_FLIGHTS", "SEARCH_ERROR"}:
                        _fail_unrecognized_terminal(driver, preflight, report_dir)
                    preflight["terminal_state"] = "EARLIER_RETURN_REJECTED"
        search_inputs["return_date"] = invalid_date.isoformat()
    else:
        committed = _ensure_route_committed(driver, wait)
        search_inputs["committed_origin_value"] = committed["origin"]
        search_inputs["committed_destination_value"] = committed["destination"]
        driver.save_screenshot(str(report_dir / (SCOPE["test_case_id"] + "-search.png")))
        search_button = wait.until(EC.element_to_be_clickable(
            (By.XPATH, "//button[normalize-space(.)='Search']")
        ))
        search_button.click()
        preflight["public_search_submitted"] = True
        driver._aerotest_public_search_submitted = True
        preflight["terminal_state"] = _observe_search(driver, wait)
        if preflight["terminal_state"] == "SEARCH_ERROR":
            for field_id, prefix in (("stationFrom", "origin"), ("stationTo", "destination")):
                fields = driver.find_elements(By.ID, field_id)
                if fields and "(" + SCOPE[prefix + "_code"] + ")" not in (fields[0].get_attribute("value") or ""):
                    preflight["status"] = "FAIL"
                    preflight["form_error"] = "Airport selection was lost at submission; not an upstream inventory outcome."
                    _write_preflight(preflight)
                    driver.save_screenshot(str(report_dir / (SCOPE["test_case_id"] + "-results.png")))
                    raise AssertionError(preflight["form_error"])
        if preflight["terminal_state"] not in {
            "RESULTS_WITH_FLIGHT_CARDS", "NO_FLIGHTS", "SEARCH_ERROR"
        }:
            _fail_unrecognized_terminal(driver, preflight, report_dir)
        if capability == "ROUND_TRIP_PUBLIC_SEARCH" and not return_date:
            raise AssertionError("Round-trip search is missing its source-backed return date.")
        if configure_party:
            expected_counts = {key: int(value) for key, value in SCOPE["passengers"].items()}
            if passenger_counts != expected_counts or displayed_total != sum(expected_counts.values()):
                raise AssertionError("The configured traveller counts or displayed total are incorrect.")

    if capability in {"IDENTICAL_ROUTE_VALIDATION", "EARLIER_RETURN_DATE_VALIDATION"}:
        if preflight["terminal_state"] not in {
            "IDENTICAL_ROUTE_SELECTION_PREVENTED",
            "IDENTICAL_ROUTE_REJECTED",
            "EARLIER_RETURN_REJECTED",
        }:
            raise AssertionError("The invalid public form state was not rejected.")
    _write_preflight(preflight)
    driver._aerotest_public_search_submitted = preflight["public_search_submitted"]
    driver._aerotest_search_outcome = preflight["terminal_state"]
    driver.save_screenshot(str(report_dir / (SCOPE["test_case_id"] + "-results.png")))
'''
    files["tests/test_live_irctc.py"] = test_source.encode("utf-8")
    files["live-scope.json"] = _json_bytes({
        **scope,
        "story_id": story_id,
        "test_case_id": test_case_id,
    })
    files["README_EXECUTION.md"] = (
        b"Story-specific public IRCTC search/form validation only. "
        b"Traveller count selector interactions are limited to KEY-3 and never include "
        b"personal details. No fare selection, login, booking, payment, cancellation, or refund.\n"
    )
    if scope.get("prebooking_authorized") is True:
        roundtrip_prebooking = story_id == "KEY-2" and scope.get("trip_type") == "Round Trip"
        approved_strategies = {"FIRST_AVAILABLE"} if roundtrip_prebooking else {"LOWEST_PRICE", "FIRST_AVAILABLE"}
        if not scope.get("prebooking_reviewer") or scope.get("fare_strategy") not in approved_strategies or (not roundtrip_prebooking and scope.get("trip_type") != "One Way"):
            raise ValueError("Pre-booking generation requires reviewed one-way source-defined fare strategy or KEY-2 round-trip FIRST_AVAILABLE scope.")
        files["public_prebooking.py"] = Path(__file__).with_name("public_prebooking.py").read_bytes()
        files["tests/test_live_irctc.py"] += b'\n    if preflight["terminal_state"] != "RESULTS_WITH_FLIGHT_CARDS":\n        blocked = "BLOCKED_SEARCH_ERROR" if preflight["terminal_state"] == "SEARCH_ERROR" else "BLOCKED_NO_INVENTORY"\n        (report_dir / "public-prebooking.json").write_text(json.dumps({"status": blocked, "evidence_classification": "LIVE", "reviewer": SCOPE["prebooking_reviewer"], "scope": "Public search observed; downstream pre-booking checks not executed", "search_outcome": preflight["terminal_state"], "checks": {}, "screenshots": {}, "credentials_entered": False, "passenger_details_entered": False, "authentication_submitted": False, "booking_submitted": False, "payment_submitted": False}, indent=2), encoding="utf-8")\n        pytest.skip(blocked)\n    from public_prebooking import inspect_public_prebooking\n    journey = inspect_public_prebooking(driver, report_dir, SCOPE["test_case_id"], authorized=SCOPE["prebooking_authorized"], reviewer=SCOPE["prebooking_reviewer"])\n    if journey["status"].startswith("BLOCKED"):\n        pytest.skip(journey["status"])\n    assert journey["status"] == "PASS", journey\n'
        if roundtrip_prebooking:
            files["roundtrip_prebooking.py"] = Path(__file__).with_name("roundtrip_prebooking.py").read_bytes()
            files["tests/test_live_irctc.py"] = files["tests/test_live_irctc.py"].replace(
                b"from public_prebooking import inspect_public_prebooking",
                b"from roundtrip_prebooking import inspect_roundtrip_prebooking as inspect_public_prebooking",
            )
        files["tests/test_live_irctc.py"] = files["tests/test_live_irctc.py"].replace(
            b'reviewer=SCOPE["prebooking_reviewer"])',
            b'reviewer=SCOPE["prebooking_reviewer"], scope={**SCOPE, "departure_date": search_inputs["departure_date"], "return_date": search_inputs["return_date"], "travel_class": travel_class})',
        )
        files["conftest.py"] = files["conftest.py"].replace(
            b"Public search/results only; no fare details, Book Now, or login action",
            b"Explicitly authorized pre-booking only; no authentication, passenger entry or transactions",
        )
        files["README_EXECUTION.md"] = (
            b"Explicitly approved source-scoped public itinerary/fare inspection and login popup open/close. "
            b"No credentials, authentication, passenger entry, booking, payment, cancellation or refund. "
            b"Additional journey checks do not imply extra independently executed test cases.\n"
        )
    return files


def _evaluate_public_search_cases(
    run: dict[str, Any], *, require_verified_live_locators: bool = True
) -> list[dict[str, Any]]:
    excluded_terms = ("fare", "login", "book", "filter", "sort", "select")
    evaluated = []
    source_issue = run.get("source_issue")
    source_issue = source_issue if isinstance(source_issue, dict) else {}
    source_text = "\n".join(
        str(source_issue.get(key) or "")
        for key in ("raw_description", "description")
    )
    source_route = re.search(
        r"\b([A-Z]{3})\s+to\s+([A-Z]{3})"
        r"[^\n]*?departure(?:\s+offset)?s?\s*\+?\s*(\d+)\s+days?\b",
        source_text,
        re.IGNORECASE,
    )
    source_route_line = next(
        (
            line
            for line in source_text.splitlines()
            if source_route and source_route.group(0).casefold() in line.casefold()
        ),
        "",
    )
    source_trip_type = re.search(
        r"\btrip\s+type\s+(?:is\s+)?(one[\s-]?way|round[\s-]?trip)\b",
        source_text,
        re.IGNORECASE,
    )
    for case in run.get("cases", []):
        reasons = []
        test_data = case.get("test_data")
        strategy = case.get("test_data_strategy")
        strategy = strategy if isinstance(strategy, dict) else {}
        values: dict[str, Any] = {}
        for source in (
            *(strategy.get("dataset_rows") or []),
            test_data if isinstance(test_data, dict) else {},
        ):
            if isinstance(source, dict):
                values.update(source)
        fields = strategy.get("fields") or []
        if isinstance(fields, list):
            for field in fields:
                if isinstance(field, dict) and field.get("value") is not None:
                    values[field.get("name", "")] = field["value"]

        normalized = {
            str(key).casefold().replace("_", "").replace("-", ""): value
            for key, value in values.items()
        }

        def value_for(*names: str) -> Any:
            for name in names:
                value = normalized.get(name.casefold().replace("_", "").replace("-", ""))
                if value is not None and value != "":
                    return value
            return None

        if source_route:
            values.setdefault("sourceCode", source_route.group(1).upper())
            values.setdefault("destinationCode", source_route.group(2).upper())
            values.setdefault("departureOffset", int(source_route.group(3)))
        if source_trip_type:
            values.setdefault(
                "tripType",
                "Round Trip"
                if "round" in source_trip_type.group(1).casefold()
                else "One Way",
            )
        elif source_route:
            route_context = source_text.casefold()
            if "round trip" in route_context:
                values.setdefault("tripType", "Round Trip")
            elif "one way" in route_context or "one-way" in route_context:
                values.setdefault("tripType", "One Way")
        normalized = {
            str(key).casefold().replace("_", "").replace("-", ""): value
            for key, value in values.items()
        }

        title = str(case.get("title") or "").casefold()
        expected = " ".join(
            str(case.get(key) or "")
            for key in ("expected_result", "objective")
        ).casefold()
        if case.get("status") != "Ready":
            reasons.append("CASE_NOT_READY")
        if case.get("automation_candidate") is not True:
            reasons.append("NOT_MARKED_AUTOMATION_CANDIDATE")
        story_id = str(run.get("story_id") or "")
        key6_results_setup = (
            story_id == "KEY-6"
            and ("filter" in title or "result" in title)
            and source_route is not None
        )
        if not key6_results_setup and (
            "search" not in title or any(term in title for term in excluded_terms)
        ):
            reasons.append("CASE_CAPABILITY_MISMATCH")
        if "result" not in expected:
            reasons.append("RESULTS_TERMINAL_STATE_NOT_SPECIFIED")
        if re.search(r"\btravell?ers?\b|\bpassenger counts?\b", title):
            reasons.append("PASSENGER_INTERACTION_OUT_OF_SCOPE")
        elif source_route_line and re.search(
            r"\b(?:[2-9]|\d{2,})\s+adults?\b|\b[1-9]\s+(?:children?|infants?)\b",
            source_route_line,
            re.IGNORECASE,
        ):
            reasons.append("PASSENGER_INTERACTION_OUT_OF_SCOPE")

        source_code = value_for("sourceCode", "originCode")
        destination_code = value_for("destinationCode", "destination")
        if str(source_code or "").strip().upper() != "BOM":
            reasons.append("SOURCE_DATA_MISSING_OR_UNSUPPORTED")
        if str(destination_code or "").strip().upper() != "DEL":
            reasons.append("DESTINATION_DATA_MISSING_OR_UNSUPPORTED")
        if source_code and destination_code and str(source_code).strip().upper() == str(destination_code).strip().upper():
            reasons.append("SOURCE_AND_DESTINATION_MUST_DIFFER")
        if str(value_for("tripType") or "").strip().casefold().replace("-", " ") != "one way":
            reasons.append("ONE_WAY_TRIP_DATA_REQUIRED")
        try:
            departure_offset = int(value_for("departureOffset"))
        except (TypeError, ValueError):
            departure_offset = None
        if departure_offset != 3:
            reasons.append("DEPARTURE_OFFSET_MUST_BE_THREE_DAYS")
        for name, expected_value in (("adults", 1), ("children", 0), ("infants", 0)):
            raw_value = value_for(name)
            if raw_value is not None:
                try:
                    value = int(raw_value)
                except (TypeError, ValueError):
                    value = None
                if value != expected_value:
                    reasons.append(f"{name.upper()}_TEST_DATA_MISMATCH")
        travel_class = value_for("travelClass")
        if travel_class is not None and str(travel_class).strip().casefold() != "economy":
            reasons.append("TRAVEL_CLASS_TEST_DATA_MISMATCH")
        if (
            require_verified_live_locators
            and str((run.get("automation") or {}).get("locator_verification_mode") or "").upper()
            != "VERIFIED_LIVE"
        ):
            reasons.append("LOCATORS_NOT_LIVE_VERIFIED")
        evaluated.append({
            "test_case_id": str(case.get("id") or ""),
            "title": str(case.get("title") or ""),
            "eligible": not reasons and bool(case.get("id")),
            "rejection_reasons": reasons,
            "locator_verification": (
                "EXISTING_LIVE_EVIDENCE_REQUIRED"
                if require_verified_live_locators
                else "FRESH_LIVE_PREFLIGHT_REQUIRED"
            ),
        })
    return evaluated


def _select_public_search_case(run: dict[str, Any]) -> str:
    candidates = _evaluate_public_search_cases(run)
    selected = next((case for case in candidates if case["eligible"]), None)
    if selected:
        return selected["test_case_id"]
    raise ValueError(
        "Live public search/results requires a Ready, data-complete, LIVE-locator-verified "
        "one-way search case mapped to the Results terminal state."
    )


def run_live_irctc_key6(
    run_id: str, root: str | Path, *, prebooking_authorized: bool = False, reviewer: str = "",
    prebooking_dataset: str = "", approve_first_available: bool = False,
    negative_dataset: str = "",
) -> dict[str, Any]:
    root = Path(root).resolve()
    run_root = root / "runs" / run_id
    run_path = run_root / "run.json"
    if not run_path.is_file():
        raise FileNotFoundError("Run not found")
    run = json.loads(run_path.read_text(encoding="utf-8"))
    if run.get("story_id") not in SUPPORTED_LIVE_STORY_KEYS:
        raise ValueError(
            "Live IRCTC support is configured for the existing KEY-1 through KEY-7 stories."
        )

    if run.get("mode") == "live" or str(run.get("status", "")).startswith("LIVE_"):
        raise ValueError("This run already has a live attempt; create a new run instead of retrying it.")
    try:
        scope = _resolve_live_scope(run)
    except ValueError as error:
        raise ValueError(f"BLOCKED_CASE_SCRIPT_MISMATCH: {error}") from error
    if negative_dataset:
        if prebooking_authorized:
            raise ValueError("Negative source validation cannot include fare or login-popup actions.")
        scope = _selected_negative_scope(run, scope, negative_dataset)
        run["live_negative_selection"] = {"source_dataset": negative_dataset, "scope": scope,
                                           "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
    if prebooking_authorized:
        reviewer = sanitize_defect_text(reviewer)
        if prebooking_authorized is not True or not reviewer.strip() or len(reviewer.strip()) > 200:
            raise ValueError("Public pre-booking requires explicit approval and a reviewer identity (up to 200 characters).")
        scope = _approved_prebooking_scope(run, scope, reviewer.strip(), dataset=prebooking_dataset,
                                           approve_first_available=approve_first_available)
        run["public_prebooking_authorization"] = {
            "reviewer": reviewer.strip(), "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "scope": scope["coverage_scope"], "authentication_allowed": False, "transactions_allowed": False,
            "source_dataset": scope.get("source_dataset"), "source_example": scope.get("source_example"), "fare_strategy_source": scope.get("fare_strategy_source"),
            "approved_test_policy": "FIRST_AVAILABLE" if scope.get("fare_strategy_source") == "HUMAN_APPROVED_TEST_POLICY" else None,
        }
        run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
    candidates = _evaluate_story_live_cases(run, scope)
    selected_case = next((case for case in candidates if case["eligible"]), None)
    if selected_case is None:
        selection_path = run_root / "agent4" / "live-case-selection.json"
        selection_path.parent.mkdir(parents=True, exist_ok=True)
        selection_path.write_bytes(_json_bytes({
            "run_id": run_id,
            "status": "BLOCKED_CASE_SCRIPT_MISMATCH",
            "evidence_classification": "REPLAY",
            "capability": scope["capability"],
            "terminal_state": "STORY_SPECIFIC_PUBLIC_OUTCOME",
            "execution_started": False,
            "evaluated_candidates": candidates,
        }))
        automation = run.setdefault("automation", {})
        automation.update({
            "eligibility_status": "BLOCKED_CASE_SCRIPT_MISMATCH",
            "planning_status": "BLOCKED_CASE_SCRIPT_MISMATCH",
            "package_status": "NO_PACKAGE",
            "agent5_handoff_status": "NOT_EXECUTED",
        })
        run.setdefault("artifacts", {})["live_case_selection"] = (
            selection_path.relative_to(root).as_posix()
        )
        classifications = run.setdefault("agent_evidence_classification", {})
        for agent in ("agent1", "agent2", "agent3"):
            classifications.setdefault(agent, "REPLAY")
        classifications.update({
            "agent4": "REPLAY",
            "agent5": "NOT_EXECUTED",
            "agent6": "NOT_EXECUTED",
        })
        run["status"] = "BLOCKED_CASE_SCRIPT_MISMATCH"
        run.setdefault("report", {}).update({
            "status": "NOT_EXECUTED",
            "summary": (
                "No Ready case satisfied the source-backed story-specific public test mapping."
            ),
        })
        run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
        raise ValueError(
            "BLOCKED_CASE_SCRIPT_MISMATCH: no eligible case; see "
            f"{selection_path} for evaluated candidates and rejection reasons."
        )
    test_case_id = selected_case["test_case_id"]
    agent4 = run_root / "agent4"
    working = agent4 / "python-working-copy-live"
    validation_dir = agent4 / "live-validation"
    report_dir = run_root / "agent5" / "live-reports"
    working.mkdir(parents=True, exist_ok=True)
    report_dir.mkdir(parents=True, exist_ok=True)

    story_id = run.get("story_id", "KEY-6")
    pytest_node = STORY_LIVE_PYTEST_NODE
    files = _build_story_live_files(story_id, test_case_id, scope)
    mapping = {
        "run_id": run_id,
        "story_id": story_id,
        "test_case_id": test_case_id,
        "capability": scope["capability"],
        "pytest_node_id": pytest_node,
        "terminal_state": (
            "INVALID_FORM_REJECTED"
            if scope["capability"] in {
                "IDENTICAL_ROUTE_VALIDATION",
                "EARLIER_RETURN_DATE_VALIDATION",
            }
            else "OBSERVABLE_PUBLIC_SEARCH_OUTCOME"
        ),
        "test_data": "runs/" + run_id + "/stories/" + story_id + "/test-cases.json",
        "execution_mode": "LIVE_BROWSER",
        "scope": scope,
    }
    files["manifests/test-case-script-mapping.json"] = _json_bytes(mapping)
    selection_path = agent4 / "live-case-selection.json"
    selection_report = {
        "run_id": run_id,
        "status": "SELECTED",
        "evidence_classification": "REPLAY",
        "capability": scope["capability"],
        "terminal_state": "STORY_SPECIFIC_PUBLIC_OUTCOME",
        "execution_started": False,
        "selected_test_case_id": test_case_id,
        "pytest_node_id": pytest_node,
        "fresh_live_locator_preflight_required": True,
        "approved_form_defaults": {
            "trip_type": scope["trip_type"],
            **scope["passengers"],
            "travel_class": scope["travel_class"],
        },
        "mapping": mapping,
        "evaluated_candidates": candidates,
    }
    selection_path.write_bytes(_json_bytes(selection_report))
    run.setdefault("artifacts", {})["live_case_selection"] = (
        selection_path.relative_to(root).as_posix()
    )
    run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
    for name, content in files.items():
        target = working / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content)

    compile_targets = ["conftest.py", "tests"] + (["public_prebooking.py"] if prebooking_authorized else [])
    if "roundtrip_prebooking.py" in files:
        compile_targets.append("roundtrip_prebooking.py")
    compile_result = subprocess.run([sys.executable, "-m", "compileall", "-q", *compile_targets], cwd=working, capture_output=True, text=True)
    collect_result = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q", "--strict-markers"], cwd=working, capture_output=True, text=True)
    if compile_result.returncode or collect_result.returncode:
        raise RuntimeError(
            "Live Agent 4 quality gate failed. "
            f"compileall: {(compile_result.stdout + compile_result.stderr)[-2000:]}; "
            f"pytest collection: {(collect_result.stdout + collect_result.stderr)[-4000:]}"
        )

    validation, validation_artifacts = _run_agent4_live_validation(
        run_id=run_id,
        test_case_id=test_case_id,
        pytest_node=pytest_node,
        working=working,
        validation_dir=validation_dir,
        run_root=run_root,
        expected_scope=scope,
    )
    if validation["status"] != "PASS":
        blocked_prebooking = validation["status"] == "BLOCKED"
        prebooking_blocker = (validation.get("public_prebooking") or {}).get("status", "BLOCKED_NO_INVENTORY")
        blocked_reason = {"BLOCKED_SEARCH_ERROR": "the public search returned an error", "BLOCKED_FARE_UNAVAILABLE": "the selected fare became unavailable", "BLOCKED_NO_FARES": "no visible fares are available", "BLOCKED_FARE_CONTEXT": "selected flight/fare association could not be established", "BLOCKED_MISSING_CONTROLS": "required controls were unavailable", "BLOCKED_FARE_RETENTION_NOT_OBSERVABLE": "the retained fare selection is not observable"}.get(prebooking_blocker, "no rendered flight inventory is available")
        automation = run.setdefault("automation", {})
        validation_path = validation_dir / "locator-validation.json"
        validation_relative_path = (
            validation_path.relative_to(root).as_posix()
            if validation_path.is_file()
            else ""
        )
        validation_artifacts = {
            "agent4_live_locator_validation": validation_relative_path,
            "pytest_html": (
                (validation_dir / "pytest.html").relative_to(root).as_posix()
                if (validation_dir / "pytest.html").is_file()
                else ""
            ),
            "junit_xml": (
                (validation_dir / "junit.xml").relative_to(root).as_posix()
                if (validation_dir / "junit.xml").is_file()
                else ""
            ),
            "automation_log": (
                (validation_dir / "console-output.txt").relative_to(root).as_posix()
                if (validation_dir / "console-output.txt").is_file()
                else ""
            ),
            "console_output": (
                (validation_dir / "console-output.txt").relative_to(root).as_posix()
                if (validation_dir / "console-output.txt").is_file()
                else ""
            ),
        }
        if prebooking_authorized:
            validation_artifacts.update({key: path.relative_to(root).as_posix() for key, path in _prebooking_artifact_paths(validation_dir, test_case_id).items()})
            for key, suffix in (("live_search_form_screenshot", "search"), ("live_search_screenshot", "results")):
                image = validation_dir / f"{test_case_id}-{suffix}.png"
                if image.is_file():
                    validation_artifacts[key] = image.relative_to(root).as_posix()
        automation.update({
            "locator_status": prebooking_blocker if blocked_prebooking else "LIVE_VALIDATION_FAILED",
            "locator_verification_mode": "LIVE_VALIDATION_FAILED",
            "live_locator_validation_status": "BLOCKED" if blocked_prebooking else "FAIL",
            "live_locator_validation": validation_relative_path,
            "package_status": "NO_PACKAGE",
            "agent5_handoff_status": "NOT_EXECUTED",
            "execution_status": "BLOCKED" if blocked_prebooking else "FAILED",
        })
        run["mode"] = "live"
        classifications = run.setdefault("agent_evidence_classification", {})
        for agent in ("agent1", "agent2", "agent3"):
            classifications.setdefault(agent, "REPLAY")
        classifications.update({
            "agent4": "LIVE",
            "agent5": "NOT_EXECUTED",
            "agent6": "NOT_EXECUTED",
        })
        run["execution"] = {
            "story_id": story_id,
            "browser": "Chrome",
            "status": "BLOCKED" if blocked_prebooking else "FAILED",
            "public_prebooking": validation.get("public_prebooking") or {},
            **({"failure_stage": "Agent 4 Public Prebooking"} if prebooking_authorized else {}),
            "execution_mode": "LIVE_BROWSER",
            "live_execution": bool(validation.get("browser")),
            "public_search_submitted": bool(
                validation.get("browser", {}).get("public_search_submitted")
            ),
            "exit_code": validation.get("exit_code"),
            "pytest_node_ids": [pytest_node],
            "results": [{
                "test_case_id": test_case_id,
                "pytest_node_id": pytest_node,
                "status": "NOT_EXECUTED" if blocked_prebooking else "FAIL",
                "failure_classification": prebooking_blocker if blocked_prebooking else "LIVE_VALIDATION_FAILURE",
            }],
            "log_path": validation_artifacts["console_output"],
            "artifacts": validation_artifacts,
            "evidence_classification": "LIVE",
        }
        run.setdefault("artifacts", {}).update({
            key: value for key, value in validation_artifacts.items() if value
        })
        run["status"] = "BLOCKED_PREBOOKING_" + prebooking_blocker.removeprefix("BLOCKED_") if blocked_prebooking else "LIVE_AGENT4_VALIDATION_FAILED"
        run.setdefault("report", {}).update({
            "status": "BLOCKED" if blocked_prebooking else "NOT_EXECUTED",
            "summary": (
                f"Public pre-booking checks were blocked because {blocked_reason}; no pass or product defect is inferred."
                if blocked_prebooking else
                "Agent 4 live search/results validation failed; Agent 5 and Agent 6 "
                "did not execute, and no package was created."
            ),
        })
        run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
        raise RuntimeError(
            (f"Public pre-booking blocked: {blocked_reason}; no package or pass was created. "
             if blocked_prebooking else "Agent 4 fresh live locator validation failed; no package was created. ")
            + f"See {validation_dir / 'locator-validation.json'}."
        )

    files["manifests/agent4-live-validation.json"] = validation_artifacts.pop(
        "manifests/agent4-live-validation.json"
    )
    files.update(validation_artifacts)
    plan_zip = agent4 / f"AEROTEST_OPS_{run_id}_LIVE_PLAN.zip"
    executable_zip = agent4 / f"AEROTEST_OPS_{run_id}_LIVE_EXECUTABLE.zip"
    plan_files = {
        "README_PLAN.md": (
            b"Non-executable LIVE validation plan. This archive contains plan metadata "
            b"only; it does not contain runnable tests or source code.\n"
        ),
        "PACKAGE_CLASSIFICATION.json": _json_bytes({
            "package_type": "NON_EXECUTABLE_PLAN",
            "executable": False,
            "execution_allowed": False,
            "evidence_classification": "LIVE",
        }),
        "AUTONOMOUS_DECISION.json": _json_bytes({
            "status": "LIVE_APPROVED_BOUNDARY_ONLY",
            "booking_allowed": False,
            "payment_allowed": False,
            "live_locator_validation_status": validation["status"],
        }),
        "handoff-schema.json": _json_bytes({
            "execution_mode": "LIVE_BROWSER",
            "package_checksum_required": True,
            "pytest_node": pytest_node,
            "live_locator_validation_required": True,
        }),
        "manifests/agent4-live-validation.json": files[
            "manifests/agent4-live-validation.json"
        ],
    }
    plan_files.update({
        path: content for path, content in files.items()
        if path.startswith("evidence/agent4-live-validation/")
    })
    plan_sha = _create_zip(plan_zip, plan_files)
    executable_sha = _create_zip(executable_zip, files)

    handoff_path = agent4 / "agent5-live-handoff.json"
    handoff = {
        "run_id": run_id,
        "story_id": story_id,
        "test_case_id": test_case_id,
        "pytest_node_id": pytest_node,
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "package_sha256": executable_sha,
        "plan_package_sha256": plan_sha,
        "allowed_actions": [
            "source-scoped public search",
            "public form validation",
            "KEY-3 traveller-count selectors without personal details",
        ],
        "forbidden_actions": ["fare details", "Book Now", "login", "credentials", "passenger entry", "booking", "payment", "cancellation", "refund"],
    }
    if prebooking_authorized:
        handoff["allowed_actions"].extend([
            "source-defined round-trip itinerary and traveller/class verification" if scope["trip_type"] == "Round Trip" else "source-defined one-way Results values without filters/sorting" if scope.get("check_results_filters") is False else "public results filters and sorting",
            f"dynamic {scope['fare_strategy']} fare inspection", "login popup open/close without authentication",
        ])
        handoff["forbidden_actions"] = ["credentials", "authentication", "passenger entry", "booking", "payment", "cancellation", "refund"]
        handoff["public_prebooking_authorization"] = run["public_prebooking_authorization"]
    handoff_path.write_text(json.dumps(handoff, indent=2), encoding="utf-8")

    if prebooking_authorized:
        for source in _prebooking_artifact_paths(validation_dir, test_case_id).values():
            (report_dir / source.name).write_bytes(source.read_bytes())
    for filename in ("pytest.html", "junit.xml", "console-output.txt"):
        source = validation_dir / filename
        if source.is_file():
            (report_dir / filename).write_bytes(source.read_bytes())
    for filename in (f"{test_case_id}-search.png", f"{test_case_id}-results.png"):
        source = validation_dir / filename
        if source.is_file():
            (report_dir / filename).write_bytes(source.read_bytes())
    console = (report_dir / "console-output.txt").read_text(
        encoding="utf-8", errors="replace"
    )

    screenshot_names = [
        f"{test_case_id}-search.png", f"{test_case_id}-results.png",
    ]
    prebooking_paths = _prebooking_artifact_paths(report_dir, test_case_id) if prebooking_authorized else {}
    screenshot_names.extend(path.name for path in prebooking_paths.values() if path.suffix == ".png")
    screenshots = {}
    evidence_paths = [report_dir / "console-output.txt"]
    if prebooking_authorized:
        evidence_paths.append(report_dir / "public-prebooking.json")
    for name in screenshot_names:
        path = report_dir / name
        if path.is_file():
            screenshots[name] = _sha(path.read_bytes())
            evidence_paths.append(path)

    status = "PASSED" if validation["status"] == "PASS" else "FAILED"
    exit_code = int(validation["exit_code"])
    (report_dir / "execution-summary.json").write_text(json.dumps({
        "run_id": run_id,
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "status": status,
        "exit_code": exit_code,
        "pytest_node_id": pytest_node,
        "test_case_id": test_case_id,
        "booking_performed": False,
        "payment_performed": False,
        "credentials_entered": False,
        "execution_count": 1,
        "reused_agent4_live_validation": True,
        **({"public_prebooking": validation["public_prebooking"], "login_popup_inspected": True, "authentication_submitted": False} if prebooking_authorized else {}),
    }, indent=2), encoding="utf-8")

    agent5_report_path = report_dir / "agent5-execution-report.json"
    agent5_report_artifact_paths = {
        "pytest_html": report_dir / "pytest.html",
        "junit_xml": report_dir / "junit.xml",
        "automation_log": report_dir / "console-output.txt",
        "console_output": report_dir / "console-output.txt",
        "execution_summary": report_dir / "execution-summary.json",
        "agent4_live_plan_zip": plan_zip,
        "agent4_live_executable_zip": executable_zip,
        "agent4_live_handoff": handoff_path,
        "agent4_live_locator_validation": validation_dir / "locator-validation.json",
    }
    agent5_report_artifact_paths.update(prebooking_paths)
    agent5_report_artifacts = {
        key: path.relative_to(root).as_posix()
        for key, path in agent5_report_artifact_paths.items()
        if path.is_file()
    }
    agent5_report_artifacts["evidence_manifest"] = (
        report_dir / "evidence-manifest.json"
    ).relative_to(root).as_posix()
    for key, filename in (
        ("live_search_screenshot", f"{test_case_id}-results.png"),
        ("live_search_form_screenshot", f"{test_case_id}-search.png"),
    ):
        screenshot_path = report_dir / filename
        if screenshot_path.is_file():
            agent5_report_artifacts[key] = screenshot_path.relative_to(root).as_posix()
    agent5_test_result = {
        "test_case_id": test_case_id,
        "pytest_node_id": pytest_node,
        "status": "PASS" if status == "PASSED" else "FAIL",
        "failure_classification": "NONE" if status == "PASSED" else "LIVE_TEST_FAILURE",
    }
    agent5_report = {
        "run_id": run_id,
        "execution_mode": "LIVE_BROWSER",
        "status": status,
        "test_case_results": [agent5_test_result],
        "pytest_node_ids": [pytest_node],
        "executed_test_case_ids": [test_case_id],
        "reused_without_execution": [],
        "execution_reasons": {
            test_case_id: f"LIVE_{scope['capability']}_EXECUTED"
        },
        "exit_code": exit_code,
        "artifacts": agent5_report_artifacts,
        "live_execution": True,
        "evidence_classification": "LIVE",
    }
    if prebooking_authorized:
        agent5_report["public_prebooking"] = validation["public_prebooking"]
    agent5_report_path.write_text(
        json.dumps(agent5_report, indent=2), encoding="utf-8"
    )
    evidence_paths.append(agent5_report_path)

    evidence_files = [report_dir / "execution-summary.json"]
    for path in evidence_paths:
        if path.is_file(): evidence_files.append(path)
    if (report_dir / "pytest.html").is_file(): evidence_files.append(report_dir / "pytest.html")
    if (report_dir / "junit.xml").is_file(): evidence_files.append(report_dir / "junit.xml")
    manifest = {
        "run_id": run_id,
        "evidence_classification": "LIVE",
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "test_case_id": test_case_id,
        "case_ids": [test_case_id],
        "package_sha256": executable_sha,
        "screenshots": screenshots,
        "files": {path.relative_to(run_root).as_posix(): _sha(path.read_bytes()) for path in evidence_files if path.is_file()},
    }
    manifest_path = report_dir / "evidence-manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    pending: list[dict[str, Any]] = []
    if status != "PASSED":
        defect_dir = run_root / "defects"
        defect_dir.mkdir(parents=True, exist_ok=True)
        pending_path = defect_dir / "pending.json"
        pending = json.loads(pending_path.read_text(encoding="utf-8")) if pending_path.is_file() else []
        draft = DefectService(pending).create_draft({
            "summary": "Live IRCTC public search/results validation failed",
            "description": console[-4000:],
            "severity": "Major",
            "test_case_id": test_case_id,
            "source": "Agent 5 live execution",
        })
        pending.append(draft)
        pending_path.write_text(json.dumps(pending, indent=2), encoding="utf-8")

    automation = run.setdefault("automation", {})
    automation.update({
        "planning_status": "LIVE_PLAN_READY",
        "eligibility_status": "ELIGIBLE_LIVE_CASE",
        "locator_status": "VERIFIED_LIVE_WORKFLOW",
        "locator_verification_mode": "VERIFIED_LIVE",
        "live_locator_validation_status": "PASS",
        "live_locator_validation": (validation_dir / "locator-validation.json").relative_to(root).as_posix(),
        "compileall_status": "PASS",
        "pytest_collection_status": "PASS",
        "quality_gate_status": "PASS",
        "static_scan_status": "PASS",
        "secret_scan_status": "PASS",
        "auto_approval_status": "LIVE_APPROVED_BOUNDARY_ONLY",
        "package_status": "LIVE_PACKAGE_VALIDATED",
        "agent5_handoff_status": "LIVE_EXECUTION_COMPLETED" if status == "PASSED" else "LIVE_EXECUTION_FAILED",
        "execution_status": status,
        "package_sha256": executable_sha,
        "generated_test_count": 1,
        "implemented_case_ids": [test_case_id],
        "python_test_mappings": [{"test_case_id": test_case_id, "pytest_node_id": pytest_node}],
    })

    execution_payload = {
        "story_id": story_id,
        "browser": "Chrome",
        "status": status,
        "execution_mode": "LIVE_BROWSER",
        "live_execution": True,
        "exit_code": exit_code,
        "execution_count": 1,
        "reused_agent4_live_validation": True,
        "pytest_node_ids": [pytest_node],
        "results": [agent5_test_result],
        "evidence_case_ids": [test_case_id],
        "log_path": (report_dir / "console-output.txt").relative_to(root).as_posix(),
        "artifacts": {
            "pytest_html": (report_dir / "pytest.html").relative_to(root).as_posix() if (report_dir / "pytest.html").is_file() else "",
            "junit_xml": (report_dir / "junit.xml").relative_to(root).as_posix() if (report_dir / "junit.xml").is_file() else "",
            "automation_log": (report_dir / "console-output.txt").relative_to(root).as_posix(),
            "console_output": (report_dir / "console-output.txt").relative_to(root).as_posix(),
            "execution_summary": (report_dir / "execution-summary.json").relative_to(root).as_posix(),
            "evidence_manifest": manifest_path.relative_to(root).as_posix(),
            "agent5_execution_report": agent5_report_path.relative_to(root).as_posix(),
            "agent4_live_plan_zip": plan_zip.relative_to(root).as_posix(),
            "agent4_live_executable_zip": executable_zip.relative_to(root).as_posix(),
            "agent4_live_handoff": handoff_path.relative_to(root).as_posix(),
            "agent4_live_locator_validation": (validation_dir / "locator-validation.json").relative_to(root).as_posix(),
        },
        "defects": pending,
        "defect_assessment": (
            f"Live {scope['capability']} only; no credentials, passenger details, "
            "booking, payment, cancellation, or refund action occurred."
            if status == "PASSED"
            else "Story-specific live public validation failed; pending human-review defect may exist."
        ),
        "evidence_classification": "LIVE",
    }
    execution_payload["artifacts"].update({
        "live_search_screenshot": (report_dir / f"{test_case_id}-results.png").relative_to(root).as_posix() if (report_dir / f"{test_case_id}-results.png").is_file() else "",
        "live_search_form_screenshot": (report_dir / f"{test_case_id}-search.png").relative_to(root).as_posix() if (report_dir / f"{test_case_id}-search.png").is_file() else "",
    })
    run["mode"] = "live"
    classifications = run.setdefault("agent_evidence_classification", {})
    for agent in ("agent1", "agent2", "agent3"):
        classifications.setdefault(agent, "REPLAY")
    classifications.update({
        "agent4": "LIVE",
        "agent5": "LIVE",
        "agent6": "LIVE",
    })
    if prebooking_authorized:
        execution_payload["public_prebooking"] = validation["public_prebooking"]
        execution_payload["artifacts"].update({key: path.relative_to(root).as_posix() for key, path in prebooking_paths.items()})
        run.setdefault("artifacts", {}).update(execution_payload["artifacts"])
    run["execution"] = execution_payload
    run["agent5_handoff"] = handoff
    run["agent5_execution_report"] = agent5_report
    run["status"] = "COMPLETED_WITH_LIVE_EVIDENCE" if status == "PASSED" else "LIVE_EXECUTION_FAILED"
    boundary_summary = (
        ("Round-trip itinerary, source traveller/class/date consistency, onward/return fare inspection and login popup open/close were explicitly approved and verified; filters/sorting and post-close fare retention were not checked. No authentication or transactions occurred."
         if scope["trip_type"] == "Round Trip" else
         "Source-specific one-way form/Results values, flight/fare inspection and login popup open/close were verified; filters/sorting were not requested. No authentication or transactions occurred."
         if scope.get("check_results_filters") is False else
         "Public filters/sorting, fare inspection and login popup open/close were explicitly approved and verified; no authentication or transactions occurred.")
        if prebooking_authorized else
        "Fare selection, login, credentials, booking, payment, cancellation, and refund flows were not executed."
    )
    scope_summary = (
        f"Partial coverage: {scope['capability']} ended at {validation['search_outcome']}. "
        f"{scope.get('coverage_scope', 'Only the mapped public search/form behavior was validated')} "
        f"Not validated: {', '.join(scope.get('not_validated', [])) or 'none listed'}. "
        "Agents 1-3 are REPLAY; Agents 4-6 are LIVE. "
        + boundary_summary
    )
    run.setdefault("report", {}).update({
        "status": "PARTIAL",
        "summary": scope_summary,
        "evidence_classification": "MIXED",
        "search_outcome": validation["search_outcome"],
    })

    rtm_path = RTMService().generate(run_id, root / "runs", run["requirements"], run["scenarios"], run["cases"], automation, execution_payload)
    rtm = json.loads(rtm_path.read_text(encoding="utf-8"))
    report_path = ReportService(root / "runs").generate(run_id, run)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    report["mode"] = "live"
    report["evidence_classification"] = "MIXED"
    report["agent_evidence_classification"] = classifications
    report["coverage_status"] = "PARTIAL"
    report["scope_summary"] = scope_summary
    report["search_outcome"] = validation["search_outcome"]
    report["live_execution"] = status == "PASSED"
    if prebooking_authorized:
        report["public_prebooking"] = validation["public_prebooking"]
    report["safety_boundary"] = (
        boundary_summary if prebooking_authorized else
        f"Live {scope['capability']} only. KEY-3 is limited to traveller-count "
        "selectors and visible totals; no passenger details, login, booking, payment, "
        "cancellation, or refund action."
    )
    report["coverage_metrics"] = rtm["summary"]["metrics"]
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    workbook = AgentWorkbookService().generate(run_id, root / "runs", run, rtm, report)
    rtm_workbook = AgentWorkbookService().generate_rtm_xlsx(run_id, root / "runs", run, rtm)

    run.setdefault("artifacts", {}).update({
        "agent4_live_plan_zip": plan_zip.relative_to(root).as_posix(),
        "agent4_live_executable_zip": executable_zip.relative_to(root).as_posix(),
        "agent4_live_handoff": handoff_path.relative_to(root).as_posix(),
        "evidence_manifest": manifest_path.relative_to(root).as_posix(),
        "pytest_html": (report_dir / "pytest.html").relative_to(root).as_posix() if (report_dir / "pytest.html").is_file() else "",
        "junit_xml": (report_dir / "junit.xml").relative_to(root).as_posix() if (report_dir / "junit.xml").is_file() else "",
        "automation_log": (report_dir / "console-output.txt").relative_to(root).as_posix(),
        "console_output": (report_dir / "console-output.txt").relative_to(root).as_posix(),
        "execution_summary": (report_dir / "execution-summary.json").relative_to(root).as_posix(),
        "agent5_execution_report": agent5_report_path.relative_to(root).as_posix(),
        "executive_summary": report_path.relative_to(root).as_posix(),
        "rtm": rtm_path.relative_to(root).as_posix(),
        "rtm_excel": rtm_workbook.relative_to(root).as_posix(),
        "agent_workbook": workbook.relative_to(root).as_posix(),
    })
    run["artifacts"].update({
        key: value for key, value in execution_payload["artifacts"].items()
        if key.startswith("live_") or key == "agent4_live_locator_validation"
    })

    run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")
    agent6_path = run_root / "agent6" / "execution-report.json"
    agent6_path.parent.mkdir(parents=True, exist_ok=True)
    agent6_path.write_text(json.dumps({
        "run_id": run_id,
        "evidence_classification": "MIXED",
        "execution_evidence_classification": "LIVE",
        "agent_evidence_classification": classifications,
        "execution_status": status,
        "live_execution": True,
        "test_case_id": test_case_id,
        "pytest_node_id": pytest_node,
        "search_outcome": validation["search_outcome"],
        "scope_summary": scope_summary,
        **({"public_prebooking": validation["public_prebooking"], "public_prebooking_authorization": run["public_prebooking_authorization"]} if prebooking_authorized else {}),
        "booking_performed": False,
        "payment_performed": False,
        "credentials_entered": False,
    }, indent=2), encoding="utf-8")
    run["artifacts"]["agent6_execution_report"] = agent6_path.relative_to(root).as_posix()
    run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")

    extent_service = ExtentReportService(root)
    extent_entry = extent_service.generate(run_id, run, rtm)
    if extent_entry is not None:
        report["extent_report"] = {
            "path": extent_entry["path"],
            "sha256": extent_entry["sha256"],
            "validated_result_count": extent_entry["validated_result_count"],
            "evidence_classification": extent_entry["evidence_classification"],
        }
        pack_entry = extent_service.add_workbook_and_pack(run_id, run, rtm, report)
        if pack_entry is not None:
            run["artifacts"]["extent_report"] = extent_entry["path"]
            run["artifacts"]["report_pack"] = pack_entry["path"]
        run["publication"] = asdict(
            ArtifactPublicationService().publish(run_id, root, run)
        )
        run_path.write_text(json.dumps(run, indent=2), encoding="utf-8")

    _write_status(run_root, "Live workflow completed" if status == "PASSED" else "Live workflow failed", terminal=console[-12000:], current_url=validation.get("browser", {}).get("url", LIVE_URL))
    return run
