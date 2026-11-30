"""Offline fare-retention evidence and public-only interaction contract."""
from copy import deepcopy
import json
from pathlib import Path

import pytest

from agent_platform.services import public_prebooking as prebooking
from test_oneway_source_assertions import Element, ImmediateWait, OfflineDriver, SCOPE


ANCESTOR = "./ancestor::*[contains(concat(' ',normalize-space(@class),' '),' modal-content ')][1]"
CLOSE = 'button.close, [aria-label="Close"], .close'
MARKERS = 'input[type="radio"], [role="radio"], [role="option"], [aria-selected], [aria-checked]'


class RetentionDriver(OfflineDriver):
    def __init__(self):
        super().__init__()
        self.reopen = lambda: None
        self.modal = None
        self.captures = []
        self.fare_modals = []
        self.flight_opens = []
        self.keep_initial_modal = False

    def open_fares(self, card):
        self.flight_opens.append(card.text)
        super().open_fares(card)
        if len(self.flight_opens) == 2:
            self.reopen()
        context = self.fares[0].children[ANCESTOR][0].text
        self.modal = Element(context)
        self.modal.children[CLOSE] = [Element("Close", click=self.close_fares)]
        self.fare_modals.append(self.modal)
        for fare in self.fares:
            fare.children[ANCESTOR] = [self.modal]

    def find_elements(self, by, selector):
        if selector == ".modal-content":
            return [self.modal] if self.modal_open and self.modal else []
        return super().find_elements(by, selector)

    def close_fares(self):
        self.actions.append("FARE CLOSE")
        self.modal.shown = False
        self.modal_open = False

    def close_login(self):
        super().close_login()
        if not self.keep_initial_modal:
            self.modal.shown = False
            self.modal_open = False
        # A different first result after popup close must never change the target.
        self.cards.reverse()

    def save_screenshot(self, filename):
        self.captures.append((Path(filename).name, self.modal_open, list(self.actions)))
        return super().save_screenshot(filename)


@pytest.fixture
def driver(monkeypatch):
    monkeypatch.setattr(prebooking, "WebDriverWait", ImmediateWait)
    return RetentionDriver()


def inspect(driver, folder, enabled=True):
    scope = deepcopy(SCOPE)
    scope["check_results_filters"] = False
    if enabled is not None:
        scope["verify_fare_retention"] = enabled
    return prebooking.inspect_public_prebooking(
        driver, folder, "KEY-7-TC-001", authorized=True, reviewer="Offline reviewer", scope=scope)


def saved(folder):
    return json.loads((folder / "public-prebooking.json").read_text(encoding="utf-8"))


def assert_safe(driver, result):
    assert driver.actions.count("BOOK NOW") == 1
    assert driver.dialog.children[".//button[normalize-space(.)='Login']"][0].clicks == 0
    assert not any(result[key] for key in (
        "credentials_entered", "authentication_submitted", "passenger_details_entered",
        "booking_submitted", "payment_submitted"))
    assert not driver.login_open
    assert driver.current_url.startswith("https://www.air.irctc.co.in/onewaytrip?")


def assert_retention_screenshot_before_close(driver, result):
    capture = next(row for row in driver.captures if row[0].endswith("-fare-retention.png"))
    assert capture[1] is True
    assert capture[2][-1] == "VIEW PRICES"
    assert "KEY-7-TC-001-results-restored.png" in result["screenshots"]
    assert "KEY-7-TC-001-fare-retention.png" in result["screenshots"]
    assert driver.actions[-1] == "FARE CLOSE"
    assert not driver.modal_open


@pytest.mark.parametrize("marker", ["aria-selected", "aria-checked", "active", "selected", "radio"])
def test_unchanged_marked_fare_is_retained_for_same_flight(driver, tmp_path, marker):
    def reopen():
        fare = driver.fares[0]
        if marker in {"active", "selected"}:
            fare.attributes["class"] = "cardFare " + marker
        elif marker == "radio":
            radio = Element(selected=True)
            radio.attributes["type"] = "radio"
            fare.children[MARKERS] = [radio]
        else:
            fare.attributes[marker] = "true"
    driver.reopen = reopen
    result = inspect(driver, tmp_path)
    check = result["checks"]["fare_retention"]
    assert result["status"] == check["status"] == "PASS"
    assert check["proof"] == "OBSERVED_SELECTED_MARKER"
    assert check["selected_fare_retained"] is True
    assert driver.flight_opens[0] == driver.flight_opens[1]
    assert driver.actions == ["VIEW PRICES", "BOOK NOW", "CLOSE", "VIEW PRICES", "FARE CLOSE"]
    assert_safe(driver, result)
    assert_retention_screenshot_before_close(driver, result)
    assert saved(tmp_path) == result


def test_single_unchanged_fare_proves_availability_not_ui_selection(driver, tmp_path):
    driver.fares = driver.fares[:1]
    result = inspect(driver, tmp_path)
    check = result["checks"]["fare_retention"]
    assert result["status"] == check["status"] == "PASS"
    assert check["proof"] == "UNIQUE_VISIBLE_AVAILABLE_FARE"
    assert check["retained_available_fare"] is True
    assert check["selected_fare_retained"] is None
    assert "no selected state is asserted" in check["reason"]
    assert_safe(driver, result)
    assert_retention_screenshot_before_close(driver, result)


@pytest.mark.parametrize("change,mismatch", [
    ("price", "fare.price"), ("name", "fare.name"), ("zero", "fare_name_or_positive_price"),
    ("selection", "fare.name"), ("context", "fare_context"),
])
def test_observed_fare_changes_persist_failure_without_second_booking(driver, tmp_path, change, mismatch):
    def reopen():
        fare = driver.fares[1 if change == "selection" else 0]
        fare.attributes["aria-selected"] = "true"
        if change == "price":
            fare.text = fare.text.replace("9000", "9500")
        elif change == "name":
            fare.text = fare.text.replace("FLEX", "OTHER")
        elif change == "zero":
            fare.text = fare.text.replace("9000", "0")
        elif change == "context":
            driver.fares[0].children[ANCESTOR][0].text = driver.fares[0].children[ANCESTOR][0].text.replace("Business", "Economy")
    driver.reopen = reopen
    with pytest.raises(ValueError, match="Fare retention mismatch"):
        inspect(driver, tmp_path)
    result = saved(tmp_path)
    assert result["status"] == "FAILED"
    assert result["checks"]["fare_retention"]["status"] == "FAILED"
    assert mismatch in result["checks"]["fare_retention"]["mismatches"]
    assert result["checks"]["fare_context"]["status"] == "PASS"
    assert result["checks"]["popup_close_restores_results"]["selected_flight_retained"] is True
    assert_safe(driver, result)
    assert_retention_screenshot_before_close(driver, result)


@pytest.mark.parametrize("markers", ["none", "both", "false", "inactive"])
def test_multiple_fares_without_unique_selection_are_blocked_not_pass(driver, tmp_path, markers):
    def reopen():
        for fare in driver.fares:
            if markers in {"both", "false"}:
                fare.attributes["aria-selected"] = "true" if markers == "both" else "false"
            elif markers == "inactive":
                fare.attributes["class"] = "inactive not-selected"
    driver.reopen = reopen
    result = inspect(driver, tmp_path)
    assert result["status"] == "BLOCKED_FARE_RETENTION_NOT_OBSERVABLE"
    check = result["checks"]["fare_retention"]
    assert check["status"] == "NOT_OBSERVABLE"
    assert check["reason_code"] == "SELECTION_NOT_OBSERVABLE"
    assert check["selected_fare_retained"] is None
    assert len(check["observed_fares"]) == 2
    assert result["checks"]["popup_close_restores_results"]["status"] == "PASS"
    assert_safe(driver, result)
    assert_retention_screenshot_before_close(driver, result)


@pytest.mark.parametrize("enabled", [False, None, "true", 1])
def test_default_or_nonliteral_optin_keeps_original_flow(driver, tmp_path, enabled):
    result = inspect(driver, tmp_path, enabled)
    assert result["status"] == "PASS"
    assert "fare_retention" not in result["checks"]
    assert result["checks"]["popup_close_restores_results"]["fare_retention"] == "NOT_CHECKED"
    assert driver.actions == ["VIEW PRICES", "BOOK NOW", "CLOSE"]
    assert len(result["screenshots"]) == 4
    assert_safe(driver, result)


def test_still_open_initial_fare_modal_is_closed_before_native_reopen(driver, tmp_path):
    driver.keep_initial_modal = True
    driver.fares = driver.fares[:1]
    result = inspect(driver, tmp_path)
    assert result["status"] == "PASS"
    assert driver.actions == ["VIEW PRICES", "BOOK NOW", "CLOSE", "FARE CLOSE", "VIEW PRICES", "FARE CLOSE"]
    assert_safe(driver, result)


def test_unavailable_retained_fare_is_dependency_blocked(driver, tmp_path):
    driver.fares = driver.fares[:1]
    driver.reopen = lambda: setattr(driver.fares[0].children[prebooking._BOOK_NOW][0], "enabled", False)
    result = inspect(driver, tmp_path)
    assert result["status"] == "BLOCKED_FARE_RETENTION_NOT_OBSERVABLE"
    assert result["checks"]["fare_retention"]["reason_code"] == "FARE_UNAVAILABLE"
    assert_safe(driver, result)


def test_ambiguous_original_flight_never_reopens_another_card(driver, tmp_path):
    original_close = driver.close_login
    def close():
        original_close()
        driver.cards.append(driver.cards[-1])
    driver.dialog.children[CLOSE][0].on_click = close
    result = inspect(driver, tmp_path)
    assert result["status"] == "BLOCKED_FARE_RETENTION_NOT_OBSERVABLE"
    assert result["checks"]["fare_retention"]["status"] == "NOT_OBSERVABLE"
    assert driver.actions == ["VIEW PRICES", "BOOK NOW", "CLOSE"]
    assert_safe(driver, result)


def test_single_fare_explicitly_not_selected_does_not_claim_retention(driver, tmp_path):
    driver.fares = driver.fares[:1]
    driver.reopen = lambda: driver.fares[0].attributes.update({"aria-selected": "false"})
    result = inspect(driver, tmp_path)
    assert result["status"] == "BLOCKED_FARE_RETENTION_NOT_OBSERVABLE"
    assert result["checks"]["fare_retention"]["status"] == "NOT_OBSERVABLE"
    assert_safe(driver, result)


def test_conflicting_active_and_unselected_markers_do_not_pass(driver, tmp_path):
    driver.reopen = lambda: driver.fares[0].attributes.update({"class": "active", "aria-selected": "false"})
    result = inspect(driver, tmp_path)
    assert result["status"] == "BLOCKED_FARE_RETENTION_NOT_OBSERVABLE"
    assert result["checks"]["fare_retention"]["reason_code"] == "CONFLICTING_SELECTION_MARKERS"
    assert_safe(driver, result)


def test_missing_original_route_context_is_detected_even_if_route_is_optional(driver, tmp_path):
    driver.fares = driver.fares[:1]
    def reopen():
        modal = driver.fares[0].children[ANCESTOR][0]
        modal.text = modal.text.replace("Mumbai (BOM) New Delhi (DEL)\n", "")
    driver.reopen = reopen
    with pytest.raises(ValueError, match="Fare retention mismatch"):
        inspect(driver, tmp_path)
    check = saved(tmp_path)["checks"]["fare_retention"]
    assert check["status"] == "FAILED"
    assert "fare_context_changed" in check["mismatches"]


def test_missing_native_close_blocks_overall_pass_even_with_retention_proof(driver, tmp_path):
    driver.fares = driver.fares[:1]
    original_open = driver.open_fares
    def open_fares(card):
        original_open(card)
        if len(driver.flight_opens) == 2:
            driver.modal.children[CLOSE] = []
    driver.open_fares = open_fares
    result = inspect(driver, tmp_path)
    assert result["status"] == "BLOCKED_MISSING_CONTROLS"
    check = result["checks"]["fare_retention"]
    assert check["status"] == "PASS"
    assert check["return_to_results"]["status"] == "BLOCKED"
    assert "KEY-7-TC-001-fare-retention.png" in result["screenshots"]
    assert_safe(driver, result)


def test_native_close_timeout_is_dependency_blocked(driver, tmp_path):
    driver.fares = driver.fares[:1]
    driver.close_fares = lambda: driver.actions.append("UNRESPONSIVE CLOSE")
    result = inspect(driver, tmp_path)
    assert result["status"] == "BLOCKED_MISSING_CONTROLS"
    assert result["checks"]["fare_retention"]["return_to_results"]["status"] == "BLOCKED"
    assert_safe(driver, result)


@pytest.mark.parametrize("availability,status", [(True, "BLOCKED_NO_FARES"), ("unavailable", "BLOCKED_FARE_UNAVAILABLE")])
def test_missing_reopened_inventory_closes_identifiable_modal_and_blocks(driver, tmp_path, availability, status):
    driver.reopen = lambda: setattr(driver, "no_fares", availability)
    result = inspect(driver, tmp_path)
    assert result["status"] == status
    check = result["checks"]["fare_retention"]
    assert check["status"] == "NOT_OBSERVABLE"
    assert check["reason_code"] == status
    assert check["return_to_results"]["status"] == "CLOSED"
    assert_safe(driver, result)
    assert_retention_screenshot_before_close(driver, result)


def test_evidence_capture_failure_still_closes_identifiable_modal(driver, tmp_path):
    driver.fares = driver.fares[:1]
    original_capture = driver.save_screenshot
    driver.save_screenshot = lambda name: False if name.endswith("-fare-retention.png") else original_capture(name)
    with pytest.raises(ValueError, match="Screenshot capture failed"):
        inspect(driver, tmp_path)
    assert driver.actions[-1] == "FARE CLOSE"
    assert not driver.modal_open
    result = saved(tmp_path)
    assert result["status"] == "FAILED"
    assert_safe(driver, result)
