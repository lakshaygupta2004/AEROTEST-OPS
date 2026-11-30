"""Independent, reviewed KEY-5 same-day discovery; never a product pass/fail gate.

Inject the generated search script's helpers explicitly (no agent4 imports):
``select_city(driver, wait, field_id, city, code) -> {selected, prevented, value}``,
``set_date(driver, wait, field_id, offset) -> datetime.date``,
``ensure_route(driver, wait) -> {origin, destination}``, and
``observe_search(driver, wait) -> terminal_state``.
The route helper may retain its original SCOPE: this module never changes that
scope, and passes departure_offset_days explicitly for BOTH date selections.
Only public Search is submitted, unless scope.same_day_submit_search is False.
Report paths are caller-owned; use a fresh report directory for each observation.
The case_id argument also accepts independent IDs such as KEY-5-SAMEDAY-001;
these identify discovery evidence, not executed negative test cases.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait


PUBLIC_URL = "https://www.air.irctc.co.in/"
ALERTS = "[role='alert'], .alert-danger, .error-message, .invalid-feedback"
CALENDAR = ".datepicker.datepicker-dropdown"


def _public_url(value: str) -> None:
    url = urlsplit(value)
    if (url.scheme != "https" or url.hostname != "www.air.irctc.co.in"
            or url.username or url.password or url.port not in (None, 443)):
        raise ValueError("Only the approved HTTPS public IRCTC Air host is allowed.")


def _error(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc).split('Stacktrace:')[0]}".strip()[:500]


def _source(scope: dict) -> tuple[dict, date]:
    if not isinstance(scope, dict):
        raise ValueError("A source-backed scope is required.")
    source = json.loads(json.dumps(scope))
    departure = source.get("departure_offset_days")
    same_day = source.get("same_day_offset_days")
    earlier_return = source.get("return_offset_days")
    if (type(departure) is not int or departure <= 0 or type(same_day) is not int
            or same_day != departure):
        raise ValueError("Same-day offset must equal the positive source departure offset.")
    if type(earlier_return) is not int or not 0 <= earlier_return < departure:
        raise ValueError("Keep the original earlier-return negative source offset unchanged.")
    for prefix in ("origin", "destination"):
        city, code = source.get(prefix + "_city"), source.get(prefix + "_code")
        if not isinstance(city, str) or not city.strip():
            raise ValueError("Source airport cities are required.")
        if not isinstance(code, str) or not re.fullmatch(r"[A-Z]{3}", code):
            raise ValueError("Source airport codes are required.")
    if source["origin_code"] == source["destination_code"]:
        raise ValueError("Same-day discovery requires different source airports.")
    if source.get("trip_type", "Round Trip") != "Round Trip":
        raise ValueError("Same-day discovery requires Round Trip.")
    if type(source.get("same_day_submit_search", True)) is not bool:
        raise ValueError("same_day_submit_search must be a boolean.")
    for key in ("url", "base_url", "target_url"):
        if key in source:
            _public_url(source[key])
    try:
        target = date.today() + timedelta(days=departure)
    except OverflowError as exc:
        raise ValueError("Source departure offset is outside the supported date range.") from exc
    return source, target


def _visible_calendar(driver):
    return next((item for item in driver.find_elements(By.CSS_SELECTOR, CALENDAR)
                 if item.is_displayed()), False)


def _disabled_same_day(driver, wait, target: date) -> dict:
    """Prove an exact, visible, in-month return-date cell is disabled.

    An absent cell, wrong month, dimmed adjacent-month cell or picker exception
    is NOT evidence of rejection. Select only the month, never force a day value.
    """
    evidence = {"target_date": target.isoformat(), "disabled": False}
    try:
        _public_url(driver.current_url)
        if not _visible_calendar(driver):
            wait.until(EC.element_to_be_clickable((By.ID, "returnDate"))).click()
        calendar = wait.until(_visible_calendar)
        month_locator = (
            By.XPATH,
            ".//div[contains(@class,'date-table-right')]//tr[.//span"
            "[contains(@class,'ML-Month') and normalize-space()='"
            + target.strftime("%B") + "'] and .//sub[normalize-space()='"
            + str(target.year) + "']]",
        )
        month = calendar.find_element(*month_locator)
        if "active" not in (month.get_attribute("class") or "").split():
            month.click()
            calendar = wait.until(_visible_calendar)
            month = calendar.find_element(*month_locator)
        if "active" not in (month.get_attribute("class") or "").split():
            evidence["reason"] = "Target month is not demonstrably active."
            return evidence
        matches = []
        for item in calendar.find_elements(
            By.XPATH, ".//div[contains(@class,'datepicker-days')]//td/span"
        ):
            lines = (item.get_attribute("innerText") or "").splitlines()
            parent = item.find_element(By.XPATH, "..")
            classes = ((item.get_attribute("class") or "") + " "
                       + (parent.get_attribute("class") or "")).split()
            if (lines and lines[0].strip() == str(target.day) and item.is_displayed()
                    and "dimmed" not in classes):
                matches.append((item, parent, classes))
        evidence["matching_visible_cells"] = len(matches)
        if len(matches) != 1:
            evidence["reason"] = "No unique exact-date cell proves unavailability."
            return evidence
        item, parent, classes = matches[0]
        evidence.update({
            "month": target.strftime("%B %Y"), "cell_classes": classes,
            "day_enabled": item.is_enabled(), "cell_enabled": parent.is_enabled(),
            "aria_disabled": [item.get_attribute("aria-disabled"),
                              parent.get_attribute("aria-disabled")],
            "disabled_attributes": [item.get_attribute("disabled"),
                                    parent.get_attribute("disabled")],
        })
        evidence["disabled"] = (
            "disabled" in classes or not evidence["day_enabled"] or not evidence["cell_enabled"]
            or any(str(value).lower() == "true" for value in evidence["aria_disabled"])
            or any(value is not None and value is not False and value != "false"
                   for value in evidence["disabled_attributes"])
        )
    except Exception as exc:
        evidence["inspection_error"] = _error(exc)
    return evidence


def _native_round_trip_target(driver):
    """Wait out eager-load layout changes without bypassing native hit testing."""
    try:
        label = EC.element_to_be_clickable((By.CSS_SELECTOR, "label[for='Round-Trip']"))(driver)
        if not label:
            return False
        ready = driver.execute_script("""
            const target = arguments[0];
            function ownsClickPoint() {
                const rect = target.getClientRects()[0];
                if (!rect || rect.width <= 0 || rect.height <= 0) return false;
                const left = Math.max(0, rect.left), right = Math.min(innerWidth, rect.right);
                const top = Math.max(0, rect.top), bottom = Math.min(innerHeight, rect.bottom);
                if (right <= left || bottom <= top) return false;
                const hit = document.elementFromPoint(
                    Math.floor((left + right) / 2), Math.floor((top + bottom) / 2)
                );
                return hit === target || (hit !== null && target.contains(hit));
            }
            target.scrollIntoView({block: 'center', inline: 'nearest'});
            if (ownsClickPoint()) return true;
            if (window.scrollY > 0) {
                window.scrollTo(0, 0);
                return ownsClickPoint();
            }
            return false;
        """, label)
        return label if ready is True else False
    except StaleElementReferenceException:
        return False


def _form(driver) -> dict:
    return {key: driver.find_element(By.ID, field).get_attribute("value") or ""
            for key, field in (("origin", "stationFrom"), ("destination", "stationTo"),
                               ("departure_date", "originDate"), ("return_date", "returnDate"))}


def _route_matches(values: dict, source: dict) -> bool:
    return all(f"({source[prefix + '_code']})" in values.get(prefix, "")
               for prefix in ("origin", "destination"))


def capture_same_day(driver, report_dir: Path, case_id: str, scope: dict, *,
                     authorized: bool, reviewer: str, select_city, set_date,
                     ensure_route, observe_search) -> dict:
    """Reset first, observe only source-backed public same-day search, persist JSON.

    Authorization/source/path errors raise before browser actions. Browser and
    unsupported product behavior yield INCONCLUSIVE, not a failing assertion.
    ACCEPTED without search means form acceptance only (mechanism says so).
    REJECTED requires an independently disabled exact-date cell or visible alert.
    All screenshots are best-effort; failures are retained in screenshot_errors.
    No callback may perform login, passenger-data, booking or payment actions.
    """
    if authorized is not True or not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("Explicit authorization and a named reviewer are required.")
    if (not isinstance(case_id, str) or len(case_id) > 120
            or not re.fullmatch(r"[A-Z][A-Z0-9_-]*-(?:TC|SAMEDAY)-\d+", case_id)):
        raise ValueError("A path-safe test case or independent SAMEDAY observation ID is required.")
    source, target = _source(scope)
    if not all(callable(callback) for callback in (select_city, set_date, ensure_route, observe_search)):
        raise ValueError("All four explicit safe public-search callbacks are required.")
    root = Path(report_dir).resolve()
    stages = ("reset-form", "configured-same-day-form", "terminal-outcome")
    names = {stage: f"{case_id}-same-day-{stage}.png" for stage in stages}
    for name in ["same-day-observation.json", *names.values()]:
        path = root / name
        if path.is_symlink() or path.resolve().parent != root or path.is_dir():
            raise ValueError("Observation outputs must be ordinary files inside report_dir.")
    root.mkdir(parents=True, exist_ok=True)
    result = {
        "case_id": case_id, "evidence_classification": "DISCOVERY_EVIDENCE",
        "live_execution": driver is not None, "outcome": "INCONCLUSIVE", "reason": "",
        "reviewer": reviewer.strip(), "authorized": True, "scope": source,
        "observed_at": datetime.now(timezone.utc).isoformat(),
        "source_offsets": {key: source[key] for key in
                           ("departure_offset_days", "return_offset_days", "same_day_offset_days")},
        "source_dates": {"departure_date": target.isoformat(), "same_day_date": target.isoformat(),
                         "original_return_date": (date.today() + timedelta(
                             days=source["return_offset_days"])).isoformat()},
        "observed_mechanisms": [], "form_configuration_complete": False,
        "public_search_submitted": False, "screenshots": {}, "screenshot_stages": {},
        "screenshot_errors": {}, "credentials_entered": False, "passenger_details_entered": False,
        "authentication_submitted": False, "booking_submitted": False, "payment_submitted": False,
    }
    attempted_screenshots = set()

    def screenshot(stage):
        attempted_screenshots.add(stage)
        try:
            if driver is None:
                raise RuntimeError("No browser is available.")
            path = root / names[stage]
            if driver.save_screenshot(str(path)) is not True:
                raise RuntimeError("Browser did not save the screenshot.")
            result["screenshots"][path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
            result["screenshot_stages"][stage] = path.name
        except Exception as exc:
            result["screenshot_errors"][stage] = _error(exc)

    try:
        if driver is None:
            raise RuntimeError("No browser is available.")
        driver.get(PUBLIC_URL)
        _public_url(driver.current_url)
        if urlsplit(driver.current_url).path not in ("", "/"):
            raise ValueError("Reset did not reach the public home form.")
        wait = WebDriverWait(driver, 30)
        wait.until(EC.visibility_of_element_located((By.ID, "stationFrom")))
        screenshot("reset-form")
        WebDriverWait(driver, 25).until(
            _native_round_trip_target,
            message="Round-Trip label remained obscured or unavailable for a native click.",
        ).click()
        wait.until(lambda current: current.find_element(By.ID, "Round-Trip").is_selected())
        for field, prefix in (("stationFrom", "origin"), ("stationTo", "destination")):
            _public_url(driver.current_url)
            selection = select_city(driver, wait, field, source[prefix + "_city"], source[prefix + "_code"])
            if not selection.get("selected") or selection.get("prevented"):
                raise ValueError("Source route was not committed for the independent observation.")
        _public_url(driver.current_url)
        departure = set_date(driver, wait, "originDate", source["departure_offset_days"])
        if departure != target:
            raise ValueError("Departure callback returned a different source date.")
        _public_url(driver.current_url)
        try:
            returned = set_date(driver, wait, "returnDate", source["same_day_offset_days"])
        except Exception as exc:
            result["date_selection_error"] = _error(exc)
            evidence = _disabled_same_day(driver, wait, target)
            result["calendar_evidence"] = evidence
            values = _form(driver)
            result["observed_form"] = values
            if (evidence["disabled"] and _route_matches(values, source)
                    and values["departure_date"].strip() == target.strftime("%d-%m-%Y")
                    and driver.find_element(By.ID, "Round-Trip").is_selected()):
                result.update(outcome="REJECTED", reason="Exact same-day return cell is disabled.")
                result["observed_mechanisms"].append("SAME_DAY_CALENDAR_DISABLED")
            else:
                result["reason"] = "Same-day selection failed without independent rejection evidence."
            return result
        if returned != target:
            raise ValueError("Return callback returned a different same-day date.")
        _public_url(driver.current_url)
        committed = ensure_route(driver, wait)
        values = _form(driver)
        result["committed_route"] = committed
        result["observed_form"] = values
        if (not _route_matches(committed, source) or not _route_matches(values, source)
                or not driver.find_element(By.ID, "Round-Trip").is_selected()
                or any(values[key].strip() != target.strftime("%d-%m-%Y")
                       for key in ("departure_date", "return_date"))):
            raise ValueError("Visible route/dates do not verify the same-day source scenario.")
        result["form_configuration_complete"] = True
        result["observed_mechanisms"].append("SAME_DAY_FORM_COMMITTED")
        screenshot("configured-same-day-form")
        if not source.get("same_day_submit_search", True):
            result.update(outcome="ACCEPTED", reason="Same-day form accepted; public Search not submitted.")
            return result
        _public_url(driver.current_url)
        wait.until(EC.element_to_be_clickable((By.XPATH, "//button[normalize-space(.)='Search']"))).click()
        result["public_search_submitted"] = True
        _public_url(driver.current_url)
        terminal = observe_search(driver, wait)
        _public_url(driver.current_url)
        result["terminal_state"] = terminal
        result["terminal_url"] = driver.current_url
        if terminal in ("RESULTS_WITH_FLIGHT_CARDS", "NO_FLIGHTS"):
            result.update(outcome="ACCEPTED", reason="Public search reached " + terminal + ".")
            result["observed_mechanisms"].append(terminal)
        elif terminal == "SEARCH_ERROR":
            alerts = [item.text.strip() for item in driver.find_elements(By.CSS_SELECTOR, ALERTS)
                      if item.is_displayed() and item.text.strip()]
            result["visible_alerts"] = alerts
            if alerts:
                result.update(outcome="REJECTED", reason="Public search displayed a visible validation/error alert.")
                result["observed_mechanisms"].append("VISIBLE_SEARCH_ALERT")
            else:
                result["reason"] = "Search error callback had no independent visible alert evidence."
        else:
            result["reason"] = "Public search outcome was not recognized."
    except Exception as exc:
        result.update(outcome="INCONCLUSIVE", reason=_error(exc))
    finally:
        for stage in stages:
            if stage not in attempted_screenshots:
                screenshot(stage)
        (root / "same-day-observation.json").write_text(
            json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    return result
