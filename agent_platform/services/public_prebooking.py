"""Explicitly authorized public results/fare/login-popup checks; never authenticate."""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from selenium.common.exceptions import (
    ElementClickInterceptedException, NoSuchElementException,
    StaleElementReferenceException, TimeoutException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait


CARDS = "div.right-searchbarbtm"
FARES = ".cardFare"
_FLIGHT_CODE = r"\b(?:[A-Z][A-Z0-9]|[0-9][A-Z])\s*-\s*\d+\b"


def parse_flight(text: str) -> dict:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    code = re.search(_FLIGHT_CODE, text)
    price = re.search(r"₹\s*([\d,]+(?:\.\d+)?)", text)
    times = re.findall(r"\b\d{2}:\d{2}\b", text)
    stops = re.search(r"\b(\d+)\s+Stop", text, re.I)
    duration = re.search(r"\b\d+h(?:\s*\d+m)?\b", text)
    if not code or not price or float(price.group(1).replace(",", "")) <= 0 or len(times) < 2 or not stops or not duration:
        raise ValueError("Rendered flight card is missing observable details.")
    code_line = next(i for i, line in enumerate(lines) if code.group() in line)
    if code_line == 0:
        raise ValueError("Flight airline name is missing.")
    return {"airline": lines[code_line - 1], "flight": code.group(), "departure": times[0],
            "arrival": times[1], "stops": int(stops.group(1)), "duration": duration.group(),
            "price": float(price.group(1).replace(",", "")), "text": text}


def parse_fare(text: str) -> dict:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    price = re.search(r"₹\s*([\d,]+(?:\.\d+)?)", text)
    heading_lines = []
    for line in lines:
        if re.search(r"\b(?:baggage|cancellation|change fees|refund)\b", line, re.I):
            break
        heading_lines.append(line)
    names = [line for line in heading_lines if not re.search(
        r"₹|\b(?:book now|adults?|child(?:ren)?|infants?|sold out|unavailable|not available)\b", line, re.I)]
    if not names or not price or float(price.group(1).replace(",", "")) <= 0:
        raise ValueError("Every rendered fare requires a nonblank name and positive price.")
    return {"name": names[0], "price": float(price.group(1).replace(",", "")), "text": text}


def select_lowest(items: list[dict]) -> dict:
    if not items:
        raise ValueError("No rendered inventory is available; do not fabricate a pass.")
    if any(item["price"] <= 0 for item in items):
        raise ValueError("Rendered prices must be positive.")
    return min(items, key=lambda item: (item["price"], item.get("flight", item.get("name", "")), item["text"]))


def _visible(driver, selector):
    return [element for element in driver.find_elements(By.CSS_SELECTOR, selector) if element.is_displayed()]


def _click(driver, element, *, filter_control=False):
    driver.execute_script("arguments[0].scrollIntoView({block:'center',inline:'nearest'});", element)
    WebDriverWait(driver, 15).until(lambda _: element.is_displayed() and element.is_enabled())
    try:
        element.click()
        return "NATIVE"
    except ElementClickInterceptedException:
        if not filter_control or not driver.execute_script("return !!arguments[0].closest('.collapsefilter');", element):
            raise
        driver.execute_script("arguments[0].click();", element)
        return "DOM_ASSISTED_STICKY_FILTER"


class _Blocked(ValueError):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _login_popup_outcome(driver):
    dialogs = _visible(driver, '[role="dialog"], .modal.show, .modal.in, [class*="login-popup"]')
    for dialog in dialogs:
        text = " ".join(dialog.text.casefold().split())
        if "fare unavailability alert" in text and "flight selected by you is not available" in text:
            raise _Blocked(
                "BLOCKED_FARE_UNAVAILABLE",
                "The site displayed Fare Unavailability Alert: selected flight is not available; search again.",
            )
    return next((dialog for dialog in dialogs if "login" in dialog.text.casefold()), False)


def _guard_results(driver):
    url = urlsplit(driver.current_url)
    if (url.scheme != "https" or url.netloc != "www.air.irctc.co.in"
            or url.path != "/onewaytrip"):
        raise ValueError("This inspector supports only the approved one-way public Results page.")
    return url


def _validate_scope(scope):
    if scope.get("fare_strategy") not in {"LOWEST_PRICE", "FIRST_AVAILABLE"}:
        raise ValueError("Unsupported source fare strategy.")
    if any(not re.fullmatch(r"[A-Z]{3}", str(scope.get(key, "")))
           for key in ("origin_code", "destination_code")):
        raise ValueError("Source airport codes are required.")
    if scope["origin_code"] == scope["destination_code"]:
        raise ValueError("Positive one-way source requires distinct airports.")
    if scope.get("return_date") != "":
        raise ValueError("One-way source must have an explicitly empty return date.")
    date.fromisoformat(scope["departure_date"])
    if scope.get("travel_class") not in {"Economy", "Premium Economy", "Business", "First"}:
        raise ValueError("The actual approved source cabin is required.")
    counts = scope.get("passengers", {})
    if (set(counts) != {"adults", "children", "infants"}
            or any(type(n) is not int or n < 0 for n in counts.values())
            or counts["adults"] < 1 or counts["infants"] > counts["adults"]):
        raise ValueError("Invalid source passenger composition.")


def _normal_date(value):
    for pattern in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(value.strip(), pattern).date().isoformat()
        except ValueError:
            continue
    return None


def _results_consistency(driver, scope):
    """Require independent URL composition and visible Results form evidence."""
    url = _guard_results(driver)
    query = parse_qs(url.query, keep_blank_values=True)
    expected = {"type": "O", "origin": scope["origin_code"],
                "destination": scope["destination_code"],
                "flight_depart_date": scope["departure_date"],
                "class": scope["travel_class"],
                **{key: str(scope["passengers"][name]) for key, name in
                   (("ADT", "adults"), ("CHD", "children"), ("INF", "infants"))}}
    observed = {"url": driver.current_url, "query": query, "dom": {}}
    errors = [f"query.{key}" for key, value in expected.items() if query.get(key) != [value]]
    for key, values in query.items():
        if "return" in key.casefold() and any(value.strip() for value in values):
            errors.append(f"query.{key}: unexpected return")
    missing = []
    for identifier in ("stationFrom", "stationTo", "originDate", "returnDate", "noOfpaxEtc"):
        controls = _visible(driver, f'[id="{identifier}"]')
        if len(controls) != 1:
            missing.append(identifier)
        else:
            observed["dom"][identifier] = controls[0].get_attribute("value") or ""
    one_way = driver.find_elements(By.ID, "One-Way")
    labels = _visible(driver, 'label[for="One-Way"]')
    observed["dom"]["One-Way"] = len(one_way) == 1 and one_way[0].is_selected()
    if len(one_way) != 1 or not (one_way[0].is_displayed() or labels):
        missing.append("One-Way")
    if not observed["dom"]["One-Way"]:
        errors.append("dom.One-Way")
    dom = observed["dom"]
    for identifier, key in (("stationFrom", "origin_code"), ("stationTo", "destination_code")):
        if not re.search(r"\(" + re.escape(scope[key]) + r"\)", dom.get(identifier, "")):
            errors.append(f"dom.{identifier}")
    if _normal_date(dom.get("originDate", "")) != scope["departure_date"]:
        errors.append("dom.originDate")
    if dom.get("returnDate", "").strip():
        errors.append("dom.returnDate")
    total = re.fullmatch(r"\s*(\d+)\s+Travell?er(?:\(s\)|s)?\s*,\s*(.*?)\s*",
                         dom.get("noOfpaxEtc", ""), re.I)
    observed["displayed_total"] = int(total.group(1)) if total else None
    observed["displayed_class"] = total.group(2) if total else None
    if not total or int(total.group(1)) != sum(scope["passengers"].values()):
        errors.append("dom.passenger_total")
    if not total or total.group(2).casefold() != scope["travel_class"].casefold():
        errors.append("dom.travel_class")
    return {"status": "BLOCKED_MISSING_CONTROLS" if missing else "FAILED" if errors else "PASS",
            "observed": observed, "mismatches": errors, "missing_controls": missing}


_BOOK_NOW = ".//*[self::button or self::a][translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ')='BOOK NOW']"
_VIEW_PRICES = ".//button[normalize-space(.)='VIEW PRICES']"
_UNAVAILABLE = r"\b(?:sold out|unavailable|not available|no fares? available|fare expired)\b"


def _enabled_controls(element, xpath):
    return [control for control in element.find_elements(By.XPATH, xpath)
            if control.is_displayed() and control.is_enabled()]


def _eligible_flights(driver, scope):
    eligible = []
    for card in _visible(driver, CARDS):
        try:
            data = parse_flight(card.text)
        except ValueError:
            continue
        if not _enabled_controls(card, _VIEW_PRICES) or re.search(_UNAVAILABLE, card.text, re.I):
            continue
        if scope:
            airports = re.findall(r"\(([A-Z]{3})\)", card.text)
            if not airports or airports[0] != scope["origin_code"] or airports[-1] != scope["destination_code"]:
                continue
        eligible.append((data, card))
    return eligible


def _choose(items, strategy):
    if not items:
        raise ValueError("No eligible current inventory.")
    return items[0] if strategy == "FIRST_AVAILABLE" else select_lowest(items)


def _fare_context(card, selected, scope):
    contexts = card.find_elements(By.XPATH, "./ancestor::*[contains(concat(' ',normalize-space(@class),' '),' modal-content ')][1]")
    if len(contexts) != 1 or not contexts[0].is_displayed() or not contexts[0].text.strip():
        return {"status": "BLOCKED_FARE_CONTEXT", "reason": "No visible fare modal context."}
    text = contexts[0].text
    codes = {re.sub(r"\s+", "", code) for code in re.findall(_FLIGHT_CODE, text)}
    expected_codes = {re.sub(r"\s+", "", code) for code in re.findall(_FLIGHT_CODE, selected["text"])}
    errors = []
    if not expected_codes or codes != expected_codes:
        errors.append("flight_codes")
    observed = {"text": text, "flight_codes": sorted(codes)}
    if scope:
        airports = re.findall(r"\(([A-Z]{3})\)", text)
        observed["route_codes"] = airports
        observed["route_status"] = "OBSERVED" if airports else "NOT_RENDERED"
        if airports and (len(airports) < 2 or airports[:2] != [scope["origin_code"], scope["destination_code"]]):
            errors.append("route")
        cabins = {" ".join(name.casefold().split()) for name in re.findall(
            r"^[ \t]*(?:(?:cabin|class)[ \t]*:[ \t]*)?(Premium[ \t]+Economy|Economy|Business|First)[ \t]*$",
            text, re.I | re.M)}
        observed["cabins"] = sorted(cabins)
        if cabins != {scope["travel_class"].casefold()}:
            errors.append("travel_class")
        counts = {}
        for key, pattern in (("adults", r"adults?"), ("children", r"child(?:ren)?"), ("infants", r"infants?")):
            values = {int(n) for n in re.findall(r"\b(\d+)\s*" + pattern + r"\b", text, re.I)}
            counts[key] = sorted(values)
            # Fare panels omit zero-count categories; never infer positive counts.
            if values != {scope["passengers"][key]} and not (not values and scope["passengers"][key] == 0):
                errors.append(f"passengers.{key}")
        observed["passenger_counts"] = counts
    return {"status": "FAILED" if errors else "PASS", "observed": observed, "mismatches": errors}


def _fare_selection_markers(card):
    """Read selection state, never infer it from a fare merely being listed."""
    markers = []
    nodes = [card, *_visible(card, 'input[type="radio"], [role="radio"], [role="option"], [aria-selected], [aria-checked]')]
    for index, node in enumerate(nodes):
        for attribute in ("aria-selected", "aria-checked"):
            value = node.get_attribute(attribute)
            if value in ("true", "false"):
                markers.append({"node": index, "attribute": attribute, "value": value,
                                "selected": value == "true"})
        if (node.get_attribute("type") or "").lower() == "radio":
            markers.append({"node": index, "attribute": "checked",
                            "selected": node.is_selected()})
        if index == 0:
            classes = set((node.get_attribute("class") or "").split())
            for value in sorted(classes & {"active", "selected", "checked"}):
                markers.append({"node": index, "attribute": "class", "value": value,
                                "selected": True})
    return markers


def _fare_retention_check(cards, selected_fare, selected_flight, scope, previous_context):
    check = {"status": "NOT_OBSERVABLE", "selected_fare_retained": None,
             "retained_available_fare": False, "previous_fare": selected_fare,
             "previous_context": previous_context, "observed_fares": [], "mismatches": []}
    for card in cards:
        item = {"text": card.text, "selection_markers": _fare_selection_markers(card),
                "context": _fare_context(card, selected_flight, scope),
                "available": bool(_enabled_controls(card, _BOOK_NOW))
                and not bool(re.search(_UNAVAILABLE, card.text, re.I))}
        try:
            item["fare"] = parse_fare(card.text)
        except ValueError as error:
            item["parse_error"] = str(error)
        check["observed_fares"].append(item)
    if any(len({marker["selected"] for marker in item["selection_markers"]}) > 1
           for item in check["observed_fares"]):
        check.update(reason="Conflicting selection markers prevent identification of the chosen fare.",
                     reason_code="CONFLICTING_SELECTION_MARKERS")
        return check
    marked = [item for item in check["observed_fares"]
              if any(marker["selected"] for marker in item["selection_markers"])]
    if len(marked) == 1:
        observed = marked[0]
        proof = "OBSERVED_SELECTED_MARKER"
    elif len(cards) == 1 and not check["observed_fares"][0]["selection_markers"]:
        observed = check["observed_fares"][0]
        proof = "UNIQUE_VISIBLE_AVAILABLE_FARE"
    else:
        check["reason"] = "No unique observable fare selection; list membership is not retention proof."
        check["reason_code"] = "SELECTION_NOT_OBSERVABLE"
        return check
    check["proof"] = proof
    context = observed["context"]
    if context["status"].startswith("BLOCKED_"):
        check["reason"] = "Reopened fare context cannot be observed."
        check["reason_code"] = "FARE_CONTEXT_NOT_OBSERVABLE"
        return check
    if context["status"] != "PASS":
        check["mismatches"].append("fare_context")
    before = {key: value for key, value in previous_context.get("observed", {}).items() if key != "text"}
    after = {key: value for key, value in context.get("observed", {}).items() if key != "text"}
    if before != after:
        check["mismatches"].append("fare_context_changed")
    fare = observed.get("fare")
    if fare is None:
        if observed["available"]:
            check["mismatches"].append("fare_name_or_positive_price")
    else:
        for key in ("name", "price"):
            if fare[key] != selected_fare[key]:
                check["mismatches"].append(f"fare.{key}")
    if check["mismatches"]:
        check.update(status="FAILED", reason="Reopened fare differs from the prior fare/context.",
                     reason_code="OBSERVED_FARE_MISMATCH")
    elif not observed["available"]:
        check.update(reason="Reopened fare is unavailable; retention is not established.",
                     reason_code="FARE_UNAVAILABLE")
    else:
        check.update(status="PASS", retained_available_fare=True,
                     selected_fare_retained=True if marked else None,
                     reason="The UI marks the unchanged fare as selected." if marked else
                     "The only visible available fare has the same name, positive price and context; no selected state is asserted.")
    return check


def _login_controls(dialog):
    users = _visible(dialog, "input[placeholder='Enter User ID']")
    passwords = _visible(dialog, 'input[type="password"]')
    buttons = _enabled_controls(dialog, ".//button[normalize-space(.)='Login']")
    if len(users) != 1 or len(passwords) != 1 or len(buttons) != 1:
        raise _Blocked("BLOCKED_MISSING_CONTROLS", "Login dialog needs visible User ID/password and an enabled exact Login button.")
    if users[0].get_attribute("value") or passwords[0].get_attribute("value"):
        raise ValueError("Login controls are unexpectedly populated; stop without authentication.")
    return {"status": "PASS", "input_types": ["text", "password"],
            "user_id_blank": True, "password_blank": True, "login_button_enabled": True,
            "login_button_clicked": False}


def inspect_public_prebooking(driver, report_dir: Path, case_id: str, *, authorized: bool,
                              reviewer: str, scope: dict | None = None) -> dict:
    """Inspect approved one-way Results; scope supplies actual cabin/date, never fallback selection.

    Blocking outcomes are persisted with screenshots, without authenticating or submitting
    a booking. Missing scope retains the original report metadata and LOWEST_PRICE default.
    Set scope['check_results_filters'] to False for core-only checks and four screenshots;
    the six omitted sort/filter checks are listed in not_requested, never marked PASS.
    scope['verify_fare_retention'] is opt-in (literal True): reopen the same flight
    through native VIEW PRICES after popup close, capture fare-retention evidence,
    then close the identified fare modal natively. PASS proves an unchanged marked
    selection or a unique unchanged available fare (not an asserted selected state).
    Ambiguous/unobservable retention returns BLOCKED_FARE_RETENTION_NOT_OBSERVABLE;
    observed name/price/context mismatches persist FAILED and raise ValueError.
    """
    if authorized is not True or not reviewer.strip():
        raise ValueError("Public pre-booking inspection requires explicit authorization and reviewer identity.")
    if not re.fullmatch(r"[A-Z][A-Z0-9_-]*-TC-\d+", case_id):
        raise ValueError("Invalid test case identifier for screenshot evidence.")
    _guard_results(driver)
    if scope is not None:
        _validate_scope(scope)
    strategy = scope["fare_strategy"] if scope is not None else "LOWEST_PRICE"
    check_results_filters = scope is None or scope.get("check_results_filters", True) is not False
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    result = {"status": "IN_PROGRESS", "evidence_classification": "LIVE", "reviewer": reviewer,
              "scope": "Public Results, dynamic fare inspection, login popup open/close only",
              "checks": {}, "screenshots": {}, "credentials_entered": False,
              "passenger_details_entered": False, "authentication_submitted": False,
              "booking_submitted": False, "payment_submitted": False}
    if scope is not None:
        result["source_scope"] = scope
    if not check_results_filters:
        result["not_requested"] = ["price_sort", "airline_filter", "stops_filter",
                                   "departure_filter", "arrival_filter", "price_filter"]
    path = report_dir / "public-prebooking.json"
    wait = WebDriverWait(driver, 25, ignored_exceptions=(StaleElementReferenceException,))

    def persist():
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    def screenshot(label):
        name = f"{case_id}-{label}.png"
        file = report_dir / name
        if not driver.save_screenshot(str(file)):
            raise ValueError("Screenshot capture failed.")
        result["screenshots"][name] = hashlib.sha256(file.read_bytes()).hexdigest()
        persist()

    def flights():
        _guard_results(driver)
        parsed = []
        rejected = []
        for card in _visible(driver, CARDS):
            try:
                parsed.append(parse_flight(card.text))
            except ValueError as error:
                rejected.append({"text": card.text, "reason": str(error)})
        if rejected:
            result["ineligible_flight_cards"] = rejected
        return parsed

    def native_click(element):
        _guard_results(driver)
        return _click(driver, element)

    def require_check(name, check):
        result["checks"][name] = check
        persist()
        if check["status"].startswith("BLOCKED_"):
            raise _Blocked(check["status"], f"{name}: {check}")
        if check["status"] != "PASS":
            raise ValueError(f"{name} does not match the approved source: {check}")

    def verify_filtered(predicate):
        def matching(_):
            data = flights()
            return data if data and all(predicate(item) for item in data) else False
        return wait.until(matching)

    def label_for(identifier):
        return driver.find_element(By.CSS_SELECTOR, f'label[for="{identifier}"]')

    def filter_click(element):
        _guard_results(driver)
        method = _click(driver, element, filter_control=True)
        result.setdefault("filter_interaction_methods", []).append(method)

    persist()
    try:
        driver.set_window_size(1440, 1000)
        if scope is not None:
            require_check("results_consistency", _results_consistency(driver, scope))
        before = flights()
        if not before:
            raise _Blocked("BLOCKED_NO_INVENTORY", "No valid current rendered flight inventory.")
        result["checks"]["flight_details"] = {"status": "PASS", "cards": len(before)}
        screenshot("results-details")
        if check_results_filters:
            sort = _visible(driver, ".right-searchbartop a")
            sort = [item for item in sort if item.text.strip() == "Price"]
            if sort:
                directions = []
                for ascending in (False, True):
                    data = flights()
                    expected = sorted((f["price"] for f in data), reverse=not ascending)
                    if [f["price"] for f in data] != expected:
                        native_click(sort[0])
                    wait.until(lambda _: [f["price"] for f in flights()] == sorted((f["price"] for f in flights()), reverse=not ascending))
                    directions.append("ascending" if ascending else "descending")
                result["checks"]["price_sort"] = {"status": "PASS", "directions": directions}
            else:
                require_check("price_sort", {"status": "BLOCKED_MISSING_CONTROLS", "reason": "No visible Price sort control."})

            options = []
            available_airlines = {item["airline"] for item in before}
            for checkbox in driver.find_elements(By.CSS_SELECTOR, 'input[id^="airline"]'):
                label = label_for(checkbox.get_attribute("id"))
                if label.is_displayed() and label.text.strip() in available_airlines:
                    options.append((label.text.strip(), checkbox.get_attribute("id")))
            if not options:
                raise _Blocked("BLOCKED_MISSING_CONTROLS", "No available airline filter matched rendered flight cards.")
            airline, identifier = sorted(options)[0]
            filter_click(label_for(identifier))
            matching = verify_filtered(lambda f: f["airline"] == airline)
            result["checks"]["airline_filter"] = {"status": "PASS", "value": airline, "cards": len(matching)}
            screenshot("airline-filter")
            filter_click(label_for(identifier))
            wait.until(lambda _: len(flights()) == len(before))

            stop = min(item["stops"] for item in before)
            filter_click(label_for(str(stop)))
            matching = verify_filtered(lambda f: f["stops"] == stop)
            result["checks"]["stops_filter"] = {"status": "PASS", "value": stop, "cards": len(matching)}
            filter_click(label_for(str(stop)))
            wait.until(lambda _: len(flights()) == len(before))

            for field, heading in (("departure", "Departure:"), ("arrival", "Arrival:")):
                hour = int(before[0][field].split(":")[0])
                low = (hour // 6) * 6
                high = low + 6
                text = f"{low:02d}:00 to {high:02d}:00"
                locator = (By.XPATH, f"//p[normalize-space(.)='{heading}']/following-sibling::div[contains(@class,'time-preference')][1]/div[.//span[normalize-space(.)='{text}']]")
                filter_click(driver.find_element(*locator))
                matching = verify_filtered(lambda f: low <= int(f[field].split(":")[0]) < high)
                result["checks"][field + "_filter"] = {"status": "PASS", "value": text, "cards": len(matching)}
                filter_click(driver.find_element(*locator))
                wait.until(lambda _: len(flights()) == len(before))

            _guard_results(driver)
            upper = driver.find_element(By.CSS_SELECTOR, ".ui-slider-handle.right-cursor")
            original_upper = float(driver.find_element(By.ID, "slider-maxvalue").get_attribute("value"))
            driver.execute_script("arguments[0].scrollIntoView({block:'center'});", upper)
            distance = max(1, int(driver.find_element(By.CSS_SELECTOR, ".ui-slider").rect["width"] / 3))
            ActionChains(driver).drag_and_drop_by_offset(upper, -distance, 0).perform()
            wait.until(lambda _: float(driver.find_element(By.ID, "slider-maxvalue").get_attribute("value")) < original_upper)
            lower = float(driver.find_element(By.ID, "slider-minvalue").get_attribute("value"))
            upper_value = float(driver.find_element(By.ID, "slider-maxvalue").get_attribute("value"))
            matching = verify_filtered(lambda f: lower <= f["price"] <= upper_value)
            result["checks"]["price_filter"] = {"status": "PASS", "minimum": lower, "maximum": upper_value, "cards": len(matching), "interaction": "NATIVE_DRAG"}
            screenshot("price-filter")
            _guard_results(driver)
            upper = driver.find_element(By.CSS_SELECTOR, ".ui-slider-handle.right-cursor")
            ActionChains(driver).drag_and_drop_by_offset(upper, distance + 5, 0).perform()
            wait.until(lambda _: len(flights()) == len(before))

        _guard_results(driver)
        if scope is not None:
            require_check("results_consistency", _results_consistency(driver, scope))
        eligible = _eligible_flights(driver, scope)
        if not eligible:
            if not any(_enabled_controls(card, _VIEW_PRICES) for card in _visible(driver, CARDS)):
                raise _Blocked("BLOCKED_MISSING_CONTROLS", "No rendered flight has a visible enabled View Prices control.")
            raise _Blocked("BLOCKED_NO_INVENTORY", "No eligible current flight matches the approved route.")
        selected = _choose([data for data, _ in eligible], strategy)
        matches = [card for data, card in eligible if data == selected]
        if len(matches) != 1:
            raise ValueError("Selected rendered flight identity is ambiguous.")
        result["selected_flight"] = selected
        result["checks"]["flight_selection"] = {"status": "PASS", "strategy": strategy, "eligible_count": len(eligible)}
        native_click(_enabled_controls(matches[0], _VIEW_PRICES)[0])

        def fare_state(_):
            _guard_results(driver)
            cards = _visible(driver, FARES)
            if cards:
                return cards
            for modal in _visible(driver, '.modal-content, [role="alert"]'):
                if re.search(_UNAVAILABLE, modal.text, re.I):
                    raise _Blocked("BLOCKED_FARE_UNAVAILABLE", "The opened fare panel explicitly reports unavailable inventory.")
            return False

        try:
            fare_cards = wait.until(fare_state)
        except TimeoutException as error:
            raise _Blocked("BLOCKED_NO_FARES", "No visible fare cards were returned; availability was not verified.") from error
        screenshot("fares")
        fares = []
        available = []
        unavailable = []
        for card in fare_cards:
            if re.search(_UNAVAILABLE, card.text, re.I):
                unavailable.append(card.text)
                continue
            fare = parse_fare(card.text)
            fares.append(fare)
            if _enabled_controls(card, _BOOK_NOW):
                available.append((fare, card))
        result["fares"] = fares
        result["unavailable_fares"] = unavailable
        if not available:
            status = "BLOCKED_FARE_UNAVAILABLE" if unavailable else "BLOCKED_MISSING_CONTROLS"
            raise _Blocked(status, "No available visible fare has an enabled Book Now control.")
        selected_fare = _choose([fare for fare, _ in available], strategy)
        selected_cards = [card for fare, card in available if fare == selected_fare]
        if len(selected_cards) != 1:
            raise ValueError("Selected fare identity is ambiguous.")
        result["selected_fare"] = selected_fare
        result["checks"]["fare_cards"] = {"status": "PASS", "count": len(fares), "strategy": strategy,
                                            "unavailable_count": len(unavailable)}
        require_check("fare_context", _fare_context(selected_cards[0], selected, scope))
        _guard_results(driver)
        results_url = driver.current_url
        book_now = _enabled_controls(selected_cards[0], _BOOK_NOW)
        if len(book_now) != 1:
            raise _Blocked("BLOCKED_MISSING_CONTROLS", "Selected fare requires one visible enabled Book Now control.")
        native_click(book_now[0])

        def login_dialog(_):
            _guard_results(driver)
            return _login_popup_outcome(driver)

        try:
            dialog = wait.until(login_dialog)
        except TimeoutException as error:
            raise _Blocked("BLOCKED_MISSING_CONTROLS", "No visible login dialog appeared.") from error
        result["checks"]["login_popup"] = _login_controls(dialog)
        screenshot("login-popup")
        close_buttons = [e for e in dialog.find_elements(By.CSS_SELECTOR, 'button.close, [aria-label="Close"], .close') if e.is_displayed()]
        if not close_buttons:
            raise _Blocked("BLOCKED_MISSING_CONTROLS", "Login popup has no visible close control.")
        native_click(close_buttons[0])
        wait.until(lambda d: not login_dialog(d))
        if driver.current_url != results_url:
            raise ValueError("Closing login popup changed the Results URL.")
        if not any(f["text"] == selected["text"] for f in flights()):
            raise ValueError("Selected flight details changed after closing login popup.")
        result["checks"]["popup_close_restores_results"] = {"status": "PASS", "results_url_retained": True,
                                                               "selected_flight_retained": True,
                                                               "fare_retention": "NOT_CHECKED"}
        screenshot("results-restored")
        if scope is not None and scope.get("verify_fare_retention", False) is True:
            retention = {"status": "NOT_OBSERVABLE", "reason_code": "REOPEN_NOT_ESTABLISHED",
                         "reason": "The same flight's fare view has not yet been reobserved."}
            result["checks"]["fare_retention"] = retention
            result["checks"]["popup_close_restores_results"]["fare_retention"] = "NOT_OBSERVABLE"
            persist()

            def close_fare_modal(cards, *, reopened=False):
                modals = []
                if not cards:
                    if not reopened:
                        return
                    expected_codes = {re.sub(r"\s+", "", code) for code in re.findall(_FLIGHT_CODE, selected["text"])}
                    modals = [modal for modal in _visible(driver, ".modal-content")
                              if {re.sub(r"\s+", "", code) for code in re.findall(_FLIGHT_CODE, modal.text)} == expected_codes
                              and not _visible(modal, 'input[type="password"]')]
                    if not modals:
                        retention["return_to_results"] = {"status": "NOT_OBSERVABLE",
                                                          "reason": "No fare modal could be safely identified for close."}
                        return
                for card in cards:
                    parents = card.find_elements(
                        By.XPATH, "./ancestor::*[contains(concat(' ',normalize-space(@class),' '),' modal-content ')][1]")
                    if len(parents) != 1 or not parents[0].is_displayed():
                        raise _Blocked("BLOCKED_MISSING_CONTROLS", "Cannot identify the fare modal for safe native close.")
                    if parents[0] not in modals:
                        modals.append(parents[0])
                if len(modals) != 1:
                    raise _Blocked("BLOCKED_MISSING_CONTROLS", "Fare modal identity is ambiguous; no close attempted.")
                modal = modals[0]
                closes = [control for control in _visible(modal, 'button.close, [aria-label="Close"], .close')
                          if control.is_enabled()]
                if len(closes) != 1:
                    raise _Blocked("BLOCKED_MISSING_CONTROLS", "Fare modal requires one visible enabled native close control.")
                native_click(closes[0])

                def closed(_):
                    _guard_results(driver)
                    try:
                        return not modal.is_displayed()
                    except StaleElementReferenceException:
                        return True

                wait.until(closed)
                if _visible(driver, FARES):
                    raise _Blocked("BLOCKED_MISSING_CONTROLS", "Fare cards remain visible after native close.")
                if reopened:
                    retention["return_to_results"] = {"status": "CLOSED", "interaction": "NATIVE_CLOSE"}

            close_fare_modal(_visible(driver, FARES))
            require_check("results_consistency", _results_consistency(driver, scope))
            matches = [card for data, card in _eligible_flights(driver, scope) if data == selected]
            if len(matches) != 1:
                raise _Blocked("BLOCKED_FARE_RETENTION_NOT_OBSERVABLE", "Cannot uniquely reopen the original rendered flight.")
            views = _enabled_controls(matches[0], _VIEW_PRICES)
            if len(views) != 1:
                raise _Blocked("BLOCKED_MISSING_CONTROLS", "Original flight requires one native VIEW PRICES control.")
            native_click(views[0])
            reopened_cards = []
            try:
                try:
                    reopened_cards = wait.until(fare_state)
                except TimeoutException as error:
                    retention.update(reason_code="BLOCKED_NO_FARES", reason="No fare cards returned on retention reopen.")
                    raise _Blocked("BLOCKED_NO_FARES", retention["reason"]) from error
                except _Blocked as error:
                    retention.update(reason_code=error.status, reason=str(error))
                    raise
                retention = _fare_retention_check(reopened_cards, selected_fare, selected, scope,
                                                 result["checks"]["fare_context"])
                result["checks"]["fare_retention"] = retention
                result["checks"]["popup_close_restores_results"]["fare_retention"] = retention["status"]
                persist()
            finally:
                try:
                    screenshot("fare-retention")
                finally:
                    try:
                        close_fare_modal(reopened_cards, reopened=True)
                    except (_Blocked, TimeoutException) as error:
                        retention["return_to_results"] = {"status": "BLOCKED", "reason": str(error)}
                        persist()
                        if retention["status"] == "FAILED":
                            raise ValueError(f"Fare retention mismatch: {retention['mismatches']}") from error
                        if isinstance(error, TimeoutException):
                            raise _Blocked("BLOCKED_MISSING_CONTROLS", "Fare modal did not close natively.") from error
                        raise
            if driver.current_url != results_url or not any(f == selected for f in flights()):
                raise ValueError("Fare retention inspection did not restore the same Results and flight.")
            retention["return_to_results"] = {"status": "PASS", "interaction": "NATIVE_CLOSE"}
            if retention["status"] == "FAILED":
                raise ValueError(f"Fare retention mismatch: {retention['mismatches']}")
            if retention["status"] != "PASS":
                raise _Blocked("BLOCKED_FARE_RETENTION_NOT_OBSERVABLE", retention["reason"])
            require_check("results_consistency", _results_consistency(driver, scope))
        result["status"] = "PASS"
        persist()
        return result
    except (_Blocked, NoSuchElementException) as error:
        result["status"] = error.status if isinstance(error, _Blocked) else "BLOCKED_MISSING_CONTROLS"
        result["error"] = str(error).split("Stacktrace:", 1)[0].strip()[:500]
        try:
            screenshot("prebooking-blocked")
        finally:
            persist()
        return result
    except Exception as error:
        result["status"] = "FAILED"
        result["error"] = f"{type(error).__name__}: {str(error).split('Stacktrace:', 1)[0].strip()[:500]}"
        try:
            screenshot("prebooking-failure")
        finally:
            persist()
        raise
