"""Reviewed round-trip public fare/login inspection; never enter or submit user data.

Scope requires FIRST_AVAILABLE fare_strategy, Round Trip, origin_code,
 destination_code, passengers (adults/children/infants), travel_class, and either
ISO departure_date/return_date or source-backed *_offset_days from today.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

if __package__:
    from .public_prebooking import _click, _visible, parse_fare
else:
    from public_prebooking import _click, _visible, parse_fare


RADIOS = {"onward": 'input[name="materialExampleRadiosL"]',
          "return": 'input[name="materialExampleRadios"]'}
DIALOGS = '[role="dialog"], .modal.show, .modal.in, [class*="login-popup"]'
CLOSE = '[aria-label="Close"], button.close, .close'
CODES = r"\b[A-Z0-9]{2}\s*-\s*\d+\b"


def _approved_url(value: str) -> None:
    url = urlsplit(value)
    if (url.scheme != "https" or url.hostname != "www.air.irctc.co.in"
            or url.path != "/roundtrip" or url.username or url.password
            or url.port not in (None, 443) or url.fragment):
        raise ValueError("Only the approved HTTPS round-trip public Results URL is allowed.")


def _source_scope(scope: dict) -> dict:
    if not isinstance(scope, dict) or scope.get("fare_strategy") != "FIRST_AVAILABLE":
        raise ValueError("Source scope requires the FIRST_AVAILABLE fare strategy.")
    if scope.get("trip_type") != "Round Trip":
        raise ValueError("Source scope requires Round Trip.")
    for key in ("origin_code", "destination_code"):
        if not isinstance(scope.get(key), str) or not re.fullmatch(r"[A-Z]{3}", scope[key]):
            raise ValueError("Source scope requires explicit airport codes.")
    if scope["origin_code"] == scope["destination_code"]:
        raise ValueError("Source airports must differ.")
    counts = scope.get("passengers")
    if not isinstance(counts, dict) or any(type(counts.get(k)) is not int or counts[k] < 0
                                          for k in ("adults", "children", "infants")):
        raise ValueError("Source scope requires explicit nonnegative passenger counts.")
    if counts["adults"] < 1 or counts["infants"] > counts["adults"]:
        raise ValueError("Source passenger counts are invalid.")
    cabin = scope.get("travel_class")
    if not isinstance(cabin, str) or not cabin.strip():
        raise ValueError("Source scope requires a cabin class.")
    dates = {}
    for key in ("departure", "return"):
        explicit = scope.get(key + "_date")
        offset = scope.get(key + "_offset_days")
        if explicit is not None:
            target = date.fromisoformat(explicit)
            if offset is not None and (type(offset) is not int or offset < 0
                                      or target != date.today() + timedelta(days=offset)):
                raise ValueError("Source date and offset disagree.")
        elif type(offset) is int and offset >= 0:
            target = date.today() + timedelta(days=offset)
        else:
            raise ValueError("Source scope requires both journey dates or offsets.")
        dates[key + "_date"] = target.isoformat()
    if dates["return_date"] <= dates["departure_date"]:
        raise ValueError("Source return date must follow departure.")
    return {"origin_code": scope["origin_code"], "destination_code": scope["destination_code"],
            "passengers": {k: counts[k] for k in ("adults", "children", "infants")},
            "travel_class": cabin, **dates}


def _validate_results_url(value: str, source: dict) -> None:
    _approved_url(value)
    query = parse_qs(urlsplit(value).query, keep_blank_values=True)
    expected = {"type": "R", "origin": source["origin_code"],
                "destination": source["destination_code"], "class": source["travel_class"],
                "flight_depart_date": source["departure_date"],
                "flight_return_date": source["return_date"],
                **{q: str(source["passengers"][k]) for q, k in
                   (("ADT", "adults"), ("CHD", "children"), ("INF", "infants"))}}
    if any(query.get(k) != [v] for k, v in expected.items()):
        raise ValueError("Results URL does not match source route, dates, counts and class.")


def _validate_results_fields(driver, source: dict, observed: dict) -> None:
    """Validate visible Results values separately from the URL's count composition."""
    selectors = {"origin": "#stationFrom", "destination": "#stationTo",
                 "departure_date": "#originDate", "return_date": "#returnDate",
                 "travellers_and_class": "#noOfpaxEtc"}
    for key, selector in selectors.items():
        controls = _visible(driver, selector)
        if len(controls) != 1:
            raise ValueError(f"Results requires one visible {selector} control.")
        observed[key] = controls[0].get_attribute("value") or ""
    trip = driver.find_elements(By.CSS_SELECTOR, "#Round-Trip")
    observed["round_trip_selected"] = (len(trip) == 1 and trip[0].get_attribute("type") == "radio"
                                       and trip[0].is_selected())
    if not observed["round_trip_selected"]:
        raise ValueError("Results Round Trip radio must remain selected.")
    for key, expected_key, other_key in (("origin", "origin_code", "destination_code"),
                                         ("destination", "destination_code", "origin_code")):
        text = observed[key]
        if (not re.search(rf"\b{re.escape(source[expected_key])}\b", text)
                or re.search(rf"\b{re.escape(source[other_key])}\b", text)):
            raise ValueError(f"Results displayed {key} does not match the source airport.")
    for key in ("departure_date", "return_date"):
        expected = date.fromisoformat(source[key]).strftime("%d-%m-%Y")
        if observed[key].strip() != expected:
            raise ValueError(f"Results displayed {key} does not match the source date.")
    summary = re.fullmatch(r"\s*(\d+)\s+Traveller(?:\(s\)|s)?\s*,\s*(\S(?:.*\S)?)\s*",
                           observed["travellers_and_class"], re.I)
    if not summary:
        raise ValueError("Results traveller total and cabin class are missing or unrecognizable.")
    observed["traveller_total"] = int(summary.group(1))
    observed["travel_class"] = summary.group(2)
    observed["expected_traveller_total"] = sum(source["passengers"].values())
    if observed["traveller_total"] != observed["expected_traveller_total"]:
        raise ValueError("Results displayed traveller total differs from adults + children + infants.")
    if observed["travel_class"].casefold() != source["travel_class"].strip().casefold():
        raise ValueError("Results displayed cabin class differs from the source selected class.")


def _flight_codes(text: str) -> list[str]:
    return [re.sub(r"\s+", "", value) for value in re.findall(CODES, text)]


def _direction(text: str, origin: str, destination: str) -> bool:
    airports = re.findall(rf"\b(?:{re.escape(origin)}|{re.escape(destination)})\b", text)
    return len(airports) >= 2 and airports[:2] == [origin, destination]


def parse_roundtrip_flight(text: str, origin: str, destination: str) -> dict:
    """Parse only observed card details: no invented airline name or duration."""
    codes = _flight_codes(text)
    times = re.findall(r"\b(?:[01]\d|2[0-3]):[0-5]\d\b", text)
    price = re.search(r"₹\s*([\d,]+(?:\.\d+)?)", text)
    if not codes or len(times) < 2 or not _direction(text, origin, destination) or not price:
        raise ValueError("Rendered itinerary lacks flight codes, times, directed route or price.")
    amount = float(price.group(1).replace(",", ""))
    if amount <= 0:
        raise ValueError("Rendered itinerary price must be positive.")
    return {"flight_codes": codes, "departure": times[0], "arrival": times[1],
            "origin_code": origin, "destination_code": destination, "price": amount, "text": text}


def _validate_fare_context(text: str, flight: dict, source: dict, leg: str) -> None:
    day = date.fromisoformat(source["departure_date" if leg == "onward" else "return_date"])
    dates = (day.isoformat(), day.strftime("%d-%b-%Y"), day.strftime("%d-%m-%Y"))
    if (not _direction(text, flight["origin_code"], flight["destination_code"])
            or not all(code in _flight_codes(text) for code in flight["flight_codes"])
            or not any(re.search(rf"(?<!\w){re.escape(value)}(?!\w)", text, re.I) for value in dates)
            or not re.search(rf"\b{re.escape(source['travel_class'])}\b", text, re.I)):
        raise ValueError(f"{leg} fare modal does not match selected flight, direction, date and class.")


def _validate_fare_counts(text: str, source: dict) -> None:
    patterns = {"adults": r"(\d+)\s+Adults?\b", "children": r"(\d+)\s+Child(?:ren)?\b",
                "infants": r"(\d+)\s+Infants?\b"}
    for key, pattern in patterns.items():
        values = [int(value) for value in re.findall(pattern, text, re.I)]
        expected = source["passengers"][key]
        if (not values and expected != 0) or any(value != expected for value in values):
            raise ValueError("Rendered fare traveller counts differ from source scope.")


class _FareUnavailable(Exception):
    pass


def inspect_roundtrip_prebooking(driver, report_dir: Path, case_id: str, *,
                                authorized: bool, reviewer: str, scope: dict) -> dict:
    """Inspect two public legs and fares, open/close blank login, and persist evidence."""
    if authorized is not True or not isinstance(reviewer, str) or not reviewer.strip():
        raise ValueError("Public pre-booking requires explicit authorization and reviewer identity.")
    if not isinstance(case_id, str) or not re.fullmatch(r"[A-Z][A-Z0-9_-]*-TC-\d+", case_id):
        raise ValueError("Invalid test case identifier for screenshot evidence.")
    _approved_url(driver.current_url)
    results_url = driver.current_url
    report_dir = Path(report_dir)
    report_dir.mkdir(parents=True, exist_ok=True)
    path = report_dir / "public-prebooking.json"
    result = {"status": "IN_PROGRESS", "evidence_classification": "LIVE", "reviewer": reviewer,
              "scope": scope, "checks": {}, "screenshots": {}, "credentials_entered": False,
              "passenger_details_entered": False, "authentication_submitted": False,
              "booking_submitted": False, "payment_submitted": False}
    wait = WebDriverWait(driver, 25, ignored_exceptions=(StaleElementReferenceException,))

    def persist():
        path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")

    def screenshot(suffix):
        name = f"{case_id}-{suffix}.png"
        file = report_dir / name
        if not driver.save_screenshot(str(file)):
            raise ValueError("Screenshot capture failed.")
        result["screenshots"][name] = hashlib.sha256(file.read_bytes()).hexdigest()
        persist()

    def boundary():
        _validate_results_url(driver.current_url, source)
        if driver.current_url != results_url:
            raise ValueError("Public Results URL changed during pre-booking inspection.")

    def fare_unavailable():
        for dialog in _visible(driver, DIALOGS + ", .modal-content, [role='alert']"):
            if re.search(r"\b(?:fare(?:s)? (?:is |are )?(?:not available|unavailable)|"
                         r"no fares? available|flight(?:s)? (?:is |are )?(?:no longer available|sold out))\b",
                         " ".join(dialog.text.split()), re.I):
                raise _FareUnavailable("Observed public fare-unavailable message.")

    def inventory(leg):
        origin, destination = source["origin_code"], source["destination_code"]
        if leg == "return":
            origin, destination = destination, origin
        observed, valid = 0, []
        for radio in driver.find_elements(By.CSS_SELECTOR, RADIOS[leg]):
            card = radio.find_element(By.XPATH, "./ancestor::*[contains(concat(' ',normalize-space(@class),' '),' right-searchbarbtm ')][1]")
            if not card.is_displayed() or not radio.is_enabled():
                continue
            observed += 1
            try:
                flight = parse_roundtrip_flight(card.text, origin, destination)
            except ValueError:
                continue
            identifier = radio.get_attribute("id")
            if not identifier:
                raise ValueError("Rendered itinerary radio has no native label identity.")
            flight.update({"radio_id": identifier, "leg": leg,
                           "airline_metadata": [{"alt": image.get_attribute("alt") or "",
                                                 "title": image.get_attribute("title") or ""}
                                                for image in card.find_elements(By.CSS_SELECTOR, "img")]})
            valid.append((flight, radio))
        if observed and not valid:
            raise ValueError(f"No valid {leg} itinerary matches the source directed route.")
        return valid

    def reacquire(leg, chosen):
        matches = [(data, radio) for data, radio in inventory(leg) if data["text"] == chosen["text"]]
        if len(matches) != 1 or matches[0][0] != chosen:
            raise ValueError(f"Selected {leg} itinerary identity is ambiguous or changed.")
        return matches[0][1]

    def selected_legs():
        boundary()
        for leg, chosen in result["selected_itineraries"].items():
            if not reacquire(leg, chosen).is_selected():
                raise ValueError(f"Selected {leg} itinerary is no longer checked.")

    def native_label(root, radio, *, fare=False):
        labels = _visible(root, "label.custom-radio" if fare else "label[for]")
        identifier = radio.get_attribute("id")
        labels = [label for label in labels if label.get_attribute("for") == identifier
                  or (fare and radio in label.find_elements(By.CSS_SELECTOR, 'input[type="radio"]'))]
        if len(labels) != 1 or not labels[0].is_enabled():
            raise ValueError("A unique enabled native radio label is required.")
        boundary()
        _click(driver, labels[0])

    def modal():
        boundary()
        fare_unavailable()
        matches = [item for item in _visible(driver, ".modal-content")
                   if "FARE OPTIONS" in " ".join(item.text.upper().split())]
        if len(matches) > 1:
            raise ValueError("Fare options modal is ambiguous.")
        return matches[0] if matches else False

    def exact_button(root, text):
        matches = [item for item in _visible(root, "button") if item.text.strip() == text]
        if len(matches) != 1 or not matches[0].is_enabled():
            raise ValueError(f"A unique enabled exact {text} button is required.")
        return matches[0]

    def inspect_fares(leg):
        def ready(_):
            root = modal()
            if not root:
                return False
            cards = _visible(root, ".cardFare")
            if not cards:
                return False
            suffix = "L" if leg == "onward" else "R"
            for card in cards:
                radios = card.find_elements(By.CSS_SELECTOR, 'input[type="radio"]')
                if len(radios) != 1:
                    raise ValueError("Fare card requires a unique radio identity.")
                if not re.fullmatch(r"moreFare.+" + suffix, radios[0].get_attribute("name") or ""):
                    return False
            return root, cards

        root, cards = wait.until(ready)
        chosen_flight = result["selected_itineraries"][leg]
        _validate_fare_context(root.text, chosen_flight, source, leg)
        fares = []
        for card in cards:
            fare = parse_fare(card.text)
            _validate_fare_counts(card.text, source)
            radios = card.find_elements(By.CSS_SELECTOR, 'input[type="radio"]')
            if len(radios) != 1 or not radios[0].get_attribute("id"):
                raise ValueError("Fare card requires a unique radio identity.")
            fare["radio_id"] = radios[0].get_attribute("id")
            fares.append((fare, radios[0].is_enabled()))
        available = [fare for fare, enabled in fares if enabled]
        if not available:
            raise _FareUnavailable(f"No selectable {leg} fare remains.")
        chosen = available[0]
        root = wait.until(lambda _: modal())
        _validate_fare_context(root.text, chosen_flight, source, leg)
        matches = [card for card in _visible(root, ".cardFare") if card.text == chosen["text"]]
        if len(matches) != 1:
            raise ValueError("Selected fare identity is ambiguous or changed.")
        card = matches[0]
        radios = card.find_elements(By.CSS_SELECTOR, 'input[type="radio"]')
        if len(radios) != 1 or radios[0].get_attribute("id") != chosen["radio_id"] or not radios[0].is_enabled():
            raise ValueError("Selected fare radio identity changed.")
        if not radios[0].is_selected():
            native_label(card, radios[0], fare=True)
        def checked(_):
            current = modal()
            if not current:
                return False
            same = [c for c in _visible(current, ".cardFare") if c.text == chosen["text"]]
            if len(same) != 1:
                raise ValueError("Selected fare changed after selection.")
            inputs = same[0].find_elements(By.CSS_SELECTOR, 'input[type="radio"]')
            return (len(inputs) == 1 and inputs[0].get_attribute("id") == chosen["radio_id"]
                    and inputs[0].is_selected())
        wait.until(checked)
        result.setdefault("fares", {})[leg] = [fare for fare, _ in fares]
        result.setdefault("selected_fares", {})[leg] = chosen
        result["checks"][leg + "_fares"] = {"status": "PASS", "count": len(fares),
                                                 "strategy": "FIRST_AVAILABLE", "context_verified": True}
        screenshot("onward-fares" if leg == "onward" else "fares")

    def login_dialog(_):
        boundary()
        fare_unavailable()
        matches = [dialog for dialog in _visible(driver, DIALOGS)
                   if "login" in dialog.text.lower() and _visible(dialog, 'input[type="password"]')]
        if not matches:
            return False
        passwords = []
        for dialog in matches:
            for password in _visible(dialog, 'input[type="password"]'):
                if password not in passwords:
                    passwords.append(password)
        if len(passwords) != 1:
            raise ValueError("Login popup is ambiguous.")
        return matches[-1]

    persist()
    try:
        source = _source_scope(scope)
        boundary()
        result["source"] = source
        fare_unavailable()
        result["observed_results"] = {}
        _validate_results_fields(driver, source, result["observed_results"])
        legs = {leg: inventory(leg) for leg in RADIOS}
        screenshot("results-details")
        if any(not items for items in legs.values()):
            result.update(status="BLOCKED_NO_INVENTORY", reason="No selectable inventory for both source journey legs.")
            persist()
            return result
        result["checks"]["results_consistency"] = {"status": "PASS", "source": source,
                                                       "rendered": result["observed_results"],
                                                       "cards": {leg: len(items) for leg, items in legs.items()}}
        result["selected_itineraries"] = {}
        for leg, items in legs.items():
            chosen = items[0][0]
            radio = reacquire(leg, chosen)
            if not radio.is_selected():
                native_label(driver, radio)
            wait.until(lambda _, leg=leg, chosen=chosen: reacquire(leg, chosen).is_selected())
            result["selected_itineraries"][leg] = chosen
        selected_legs()
        for leg in RADIOS:
            result["checks"][leg + "_itinerary"] = {"status": "PASS", "strategy": "FIRST_AVAILABLE",
                                                         "selected": result["selected_itineraries"][leg]}
        screenshot("itinerary-selection")
        selected_legs()
        _click(driver, exact_button(driver, "BOOK"))
        inspect_fares("onward")
        selected_legs()
        root = wait.until(lambda _: modal())
        _validate_fare_context(root.text, result["selected_itineraries"]["onward"], source, "onward")
        _click(driver, exact_button(root, "CONTINUE"))
        inspect_fares("return")
        selected_legs()
        root = wait.until(lambda _: modal())
        _validate_fare_context(root.text, result["selected_itineraries"]["return"], source, "return")
        _click(driver, exact_button(root, "BOOK NOW"))
        dialog = wait.until(login_dialog)
        inputs = _visible(dialog, "input")
        usernames = _visible(dialog, 'input[placeholder="Enter User ID"]')
        passwords = _visible(dialog, 'input[type="password"]')
        credentials = [item for item in inputs if item.get_attribute("type") in {"text", "email", "password"}]
        types = [item.get_attribute("type") for item in credentials]
        if (len(usernames) != 1 or len(passwords) != 1 or usernames[0] not in credentials
                or passwords[0] not in credentials or usernames[0].get_attribute("type") not in {"text", "email"}
                or any(item.get_attribute("value") != "" for item in credentials)):
            raise ValueError("Visible Enter User ID and password controls must exist and be blank; stop without authentication.")
        login_button = exact_button(dialog, "Login")
        result["checks"]["login_popup"] = {"status": "PASS", "input_types": types,
                                             "username_selector": 'input[placeholder="Enter User ID"]',
                                             "username_visible_and_blank": True, "password_visible_and_blank": True,
                                             "login_button": {"text": login_button.text.strip(),
                                                              "visible": True, "enabled": True, "clicked": False}}
        screenshot("login-popup")
        close = _visible(dialog, CLOSE)
        if len(close) != 1 or not close[0].is_enabled():
            raise ValueError("Login popup requires a unique native close control.")
        boundary()
        _click(driver, close[0])
        wait.until(lambda d: not login_dialog(d))
        selected_legs()
        result["checks"]["popup_close_restores_results"] = {"status": "PASS", "selected_legs_retained": True,
                                                               "fare_retention": "NOT_CHECKED"}
        screenshot("results-restored")
        result["status"] = "PASS"
        persist()
        return result
    except _FareUnavailable as error:
        result.update(status="BLOCKED_FARE_UNAVAILABLE", reason=str(error)[:500])
        screenshot("prebooking-failure")
        persist()
        return result
    except Exception as error:
        result["status"] = "FAILED"
        result["error"] = f"{type(error).__name__}: {str(error).split('Stacktrace:', 1)[0].strip()}"[:500]
        try:
            screenshot("prebooking-failure")
        except Exception:
            result["screenshot_error"] = "Failure screenshot could not be captured."
        finally:
            persist()
        raise
