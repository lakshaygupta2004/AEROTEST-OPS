"""Offline contracts: no browser launch, network, personal data or temporary directories."""
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import shutil
from uuid import uuid4

import pytest
from selenium.common.exceptions import ElementClickInterceptedException, TimeoutException
from selenium.webdriver.common.by import By

from agent_platform.services import same_day_discovery as subject


CASE = "KEY-5-TC-001"
SCOPE = {"trip_type": "Round Trip", "origin_city": "New Delhi", "origin_code": "DEL",
         "destination_city": "Mumbai", "destination_code": "BOM", "departure_offset_days": 7,
         "return_offset_days": 3, "same_day_offset_days": 7}


class Element:
    def __init__(self, text="", *, attrs=None, visible=True, enabled=True, selected=False, action=None):
        self.text, self.attrs = text, attrs or {}
        self.visible, self.enabled, self.selected = visible, enabled, selected
        self.action = action
        self.parent = None

    def get_attribute(self, name):
        return self.attrs.get(name)

    def is_displayed(self):
        return self.visible

    def is_enabled(self):
        return self.enabled

    def is_selected(self):
        return self.selected

    def click(self):
        assert self.visible and self.enabled
        if self.action:
            self.action()

    def find_element(self, by, selector):
        assert (by, selector) == (By.XPATH, "..")
        return self.parent


class Calendar(Element):
    def __init__(self, target):
        super().__init__()
        self.target = target
        self.month = Element(attrs={"class": "active"})
        self.days = [Element(attrs={"innerText": str(target.day), "class": ""})]
        self.days[0].parent = Element(attrs={"class": "date disabled"})

    def find_element(self, by, selector):
        assert by == By.XPATH and "date-table-right" in selector
        assert self.target.strftime("%B") in selector and str(self.target.year) in selector
        return self.month

    def find_elements(self, by, selector):
        assert by == By.XPATH and "datepicker-days" in selector
        return self.days


class Browser:
    def __init__(self):
        self.current_url = "https://www.air.irctc.co.in/roundtrip?previous=negative"
        self.actions = []
        self.fields = {}
        self.alerts = []
        self.calendar = Calendar(date.today() + timedelta(days=7))
        self.calendar_open = False
        self.reset_url = subject.PUBLIC_URL
        self.reset_error = False
        self.screenshot_failure = False
        self.trip_scrolled = False
        self.trip_interception = False
        self.hit_targets = [True]
        self.wait_timeouts = []

    def get(self, url):
        self.actions.append(("get", url))
        if self.reset_error:
            raise RuntimeError("Navigation failed. Stacktrace: unnecessary details")
        self.current_url = self.reset_url
        self.fields = {name: Element(attrs={"value": ""}) for name in
                       ("stationFrom", "stationTo", "originDate", "returnDate")}
        self.fields["Round-Trip"] = Element()
        self.fields["returnDate"].action = lambda: setattr(self, "calendar_open", True)

    def find_element(self, by, selector):
        if by == By.ID:
            return self.fields[selector]
        if (by, selector) == (By.CSS_SELECTOR, "label[for='Round-Trip']"):
            def select():
                self.actions.append(("round_trip",))
                if not self.trip_scrolled or self.trip_interception:
                    raise ElementClickInterceptedException("An overlay intercepted the Round-Trip label")
                self.fields["Round-Trip"].selected = True
            return Element(attrs={"for": "Round-Trip"}, action=select)
        if (by, selector) == (By.XPATH, "//button[normalize-space(.)='Search']"):
            return Element(action=lambda: self.actions.append(("search",)))
        raise AssertionError(f"Unexpected interaction: {by} {selector}")

    def find_elements(self, by, selector):
        assert by == By.CSS_SELECTOR
        if selector == subject.CALENDAR:
            return [self.calendar] if self.calendar_open else []
        if selector == subject.ALERTS:
            return self.alerts
        raise AssertionError(f"Unexpected lookup: {selector}")

    def execute_script(self, script, element):
        assert "scrollIntoView({block: 'center', inline: 'nearest'})" in script
        assert "getClientRects()[0]" in script and "document.elementFromPoint(" in script
        assert "hit === target" in script and "target.contains(hit)" in script
        assert "window.scrollTo(0, 0)" in script and ".click(" not in script
        assert element.get_attribute("for") == "Round-Trip"
        assert element.is_displayed() and element.is_enabled()
        self.actions.append(("scroll_round_trip",))
        self.trip_scrolled = True
        ready = self.hit_targets.pop(0) if len(self.hit_targets) > 1 else self.hit_targets[0]
        self.actions.append(("hit_target", ready))
        return ready

    def save_screenshot(self, path):
        self.actions.append(("screenshot", Path(path).name))
        if self.screenshot_failure:
            return False
        Path(path).write_bytes(b"offline screenshot bytes: " + Path(path).name.encode())
        return True


class ImmediateWait:
    def __init__(self, driver, timeout, *args, **kwargs):
        self.driver = driver
        driver.wait_timeouts.append(timeout)

    def until(self, predicate, message=""):
        for _ in range(3):
            result = predicate(self.driver)
            if result:
                return result
        raise TimeoutException(message or "Offline condition did not match")


class Helpers:
    def __init__(self):
        self.terminal = "RESULTS_WITH_FLIGHT_CARDS"
        self.return_error = None
        self.departure_error = None
        self.bad_route = False
        self.bad_date = False
        self.prevented = False
        self.bad_callback_date = False
        self.redirect = None

    def select_city(self, driver, wait, field, city, code):
        driver.actions.append(("select_city", field, city, code))
        value = f"{city} ({code})"
        driver.fields[field].attrs["value"] = value
        return {"selected": not self.prevented, "prevented": self.prevented, "value": value}

    def set_date(self, driver, wait, field, offset):
        driver.actions.append(("set_date", field, offset))
        if field == "originDate" and self.departure_error:
            raise self.departure_error
        if field == "returnDate" and self.return_error:
            driver.calendar_open = True
            raise self.return_error
        target = date.today() + timedelta(days=offset)
        driver.fields[field].attrs["value"] = target.strftime("%d-%m-%Y")
        if field == "returnDate" and self.bad_callback_date:
            return target + timedelta(days=1)
        return target

    def ensure_route(self, driver, wait):
        driver.actions.append(("ensure_route",))
        if self.bad_route:
            driver.fields["stationFrom"].attrs["value"] = "Wrong (BLR)"
        if self.bad_date:
            driver.fields["returnDate"].attrs["value"] = "01-01-2001"
        return {"origin": driver.fields["stationFrom"].attrs["value"],
                "destination": driver.fields["stationTo"].attrs["value"]}

    def observe_search(self, driver, wait):
        driver.actions.append(("observe_search",))
        if self.redirect:
            driver.current_url = self.redirect
        return self.terminal


@pytest.fixture
def report_dir():
    path = Path(__file__).parent / ("same-day-test-" + uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path)


@pytest.fixture
def browser(monkeypatch):
    monkeypatch.setattr(subject, "WebDriverWait", ImmediateWait)
    return Browser()


@pytest.fixture
def helpers():
    return Helpers()


def capture(browser, report_dir, helpers, **overrides):
    args = {"authorized": True, "reviewer": "QA reviewer", "scope": deepcopy(SCOPE),
            "select_city": helpers.select_city, "set_date": helpers.set_date,
            "ensure_route": helpers.ensure_route, "observe_search": helpers.observe_search}
    args.update(overrides)
    return subject.capture_same_day(browser, report_dir, CASE, **args)


def assert_persisted(result, report_dir):
    assert json.loads((report_dir / "same-day-observation.json").read_text(encoding="utf-8")) == result
    assert result["evidence_classification"] == "DISCOVERY_EVIDENCE"
    assert "status" not in result
    for key in ("credentials_entered", "passenger_details_entered", "authentication_submitted",
                "booking_submitted", "payment_submitted"):
        assert result[key] is False
    assert len(result["screenshot_stages"]) == 3
    for name, digest in result["screenshots"].items():
        assert digest == hashlib.sha256((report_dir / name).read_bytes()).hexdigest()


@pytest.mark.parametrize("terminal", ["RESULTS_WITH_FLIGHT_CARDS", "NO_FLIGHTS"])
def test_reset_source_offsets_dates_and_accepted_search(browser, report_dir, helpers, terminal):
    helpers.terminal = terminal
    source = deepcopy(SCOPE)
    result = capture(browser, report_dir, helpers, scope=source)
    assert source == SCOPE == result["scope"]
    assert browser.actions[0] == ("get", subject.PUBLIC_URL)
    assert [a for a in browser.actions if a[0] == "set_date"] == [
        ("set_date", "originDate", 7), ("set_date", "returnDate", 7)]
    assert [a for a in browser.actions if a[0] == "select_city"] == [
        ("select_city", "stationFrom", "New Delhi", "DEL"),
        ("select_city", "stationTo", "Mumbai", "BOM")]
    assert result["outcome"] == "ACCEPTED" and result["live_execution"] is True
    assert result["terminal_state"] == terminal and result["public_search_submitted"] is True
    assert result["form_configuration_complete"] is True
    assert result["source_offsets"]["return_offset_days"] == 3
    assert result["observed_form"]["departure_date"] == result["observed_form"]["return_date"]
    assert browser.actions.index(("round_trip",)) < browser.actions.index(("set_date", "originDate", 7))
    assert_persisted(result, report_dir)


def test_round_trip_scroll_precedes_native_click_after_reset(browser, report_dir, helpers):
    result = capture(browser, report_dir, helpers)
    assert browser.actions[0] == ("get", subject.PUBLIC_URL)
    assert browser.actions.index(("scroll_round_trip",)) < browser.actions.index(("round_trip",))
    assert browser.fields["Round-Trip"].is_selected()
    assert result["outcome"] == "ACCEPTED"
    assert_persisted(result, report_dir)


def test_hit_target_obscured_then_ready_waits_before_native_click(browser, report_dir, helpers):
    browser.hit_targets = [False, True]
    result = capture(browser, report_dir, helpers)
    assert browser.actions[0] == ("get", subject.PUBLIC_URL)
    assert 25 in browser.wait_timeouts
    assert [action for action in browser.actions if action[0] == "hit_target"] == [
        ("hit_target", False), ("hit_target", True)]
    assert browser.actions.index(("hit_target", True)) < browser.actions.index(("round_trip",))
    assert browser.actions.count(("round_trip",)) == 1
    assert result["outcome"] == "ACCEPTED"
    assert_persisted(result, report_dir)


def test_always_obscured_target_times_out_without_native_click(browser, report_dir, helpers):
    browser.hit_targets = [False]
    result = capture(browser, report_dir, helpers)
    assert browser.actions[0] == ("get", subject.PUBLIC_URL)
    assert 25 in browser.wait_timeouts
    assert browser.actions.count(("hit_target", False)) == 3
    assert not any(action[0] in ("round_trip", "select_city", "set_date", "search")
                   for action in browser.actions)
    assert result["outcome"] == "INCONCLUSIVE" and "TimeoutException" in result["reason"]
    assert "remained obscured" in result["reason"]
    assert not result["form_configuration_complete"] and not result["public_search_submitted"]
    assert_persisted(result, report_dir)


def test_unknown_label_interception_stays_inconclusive(browser, report_dir, helpers):
    browser.trip_interception = True
    result = capture(browser, report_dir, helpers)
    assert browser.actions[0] == ("get", subject.PUBLIC_URL)
    assert browser.actions.index(("scroll_round_trip",)) < browser.actions.index(("round_trip",))
    assert browser.actions.count(("round_trip",)) == 1
    assert result["outcome"] == "INCONCLUSIVE"
    assert "ElementClickInterceptedException" in result["reason"]
    assert not result["form_configuration_complete"] and not result["public_search_submitted"]
    assert not any(action[0] in ("select_city", "set_date", "search") for action in browser.actions)
    assert_persisted(result, report_dir)


def test_form_only_does_not_submit_search(browser, report_dir, helpers):
    result = capture(browser, report_dir, helpers, scope={**SCOPE, "same_day_submit_search": False})
    assert result["outcome"] == "ACCEPTED" and not result["public_search_submitted"]
    assert ("search",) not in browser.actions and ("observe_search",) not in browser.actions
    assert result["observed_mechanisms"] == ["SAME_DAY_FORM_COMMITTED"]
    assert_persisted(result, report_dir)


@pytest.mark.parametrize("mode", ["parent_class", "span_class", "parent_aria", "span_aria", "not_enabled", "attribute"])
def test_exact_disabled_day_is_rejection(browser, report_dir, helpers, mode):
    helpers.return_error = AssertionError("Return date did not retain source date")
    day = browser.calendar.days[0]
    day.parent.attrs["class"] = "date"
    if mode == "parent_class":
        day.parent.attrs["class"] += " disabled"
    elif mode == "span_class":
        day.attrs["class"] = "disabled"
    elif mode == "parent_aria":
        day.parent.attrs["aria-disabled"] = "true"
    elif mode == "span_aria":
        day.attrs["aria-disabled"] = "true"
    elif mode == "not_enabled":
        day.enabled = False
    else:
        day.attrs["disabled"] = "true"
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "REJECTED"
    assert result["calendar_evidence"]["disabled"] is True
    assert not result["public_search_submitted"] and not result["form_configuration_complete"]
    assert result["observed_mechanisms"] == ["SAME_DAY_CALENDAR_DISABLED"]
    assert_persisted(result, report_dir)


@pytest.mark.parametrize("mode", ["absent", "enabled", "dimmed", "wrong_day", "wrong_month", "duplicate", "hidden"])
def test_unproven_calendar_rejection_is_inconclusive(browser, report_dir, helpers, mode):
    helpers.return_error = TimeoutException("Unrelated callback failure")
    day = browser.calendar.days[0]
    if mode == "absent":
        browser.calendar.days = []
    elif mode == "enabled":
        day.parent.attrs["class"] = "date"
    elif mode == "dimmed":
        day.attrs["class"] = "dimmed disabled"
    elif mode == "wrong_day":
        day.attrs["innerText"] = "99"
    elif mode == "wrong_month":
        browser.calendar.month.attrs["class"] = ""
    elif mode == "duplicate":
        browser.calendar.days.append(day)
    else:
        day.visible = False
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "INCONCLUSIVE"
    assert not result["calendar_evidence"]["disabled"]
    assert not result["public_search_submitted"]
    assert_persisted(result, report_dir)


def test_visible_search_alert_retains_actual_text(browser, report_dir, helpers):
    helpers.terminal = "SEARCH_ERROR"
    browser.alerts = [Element("Return must be later than departure"), Element("hidden footer", visible=False)]
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "REJECTED"
    assert result["visible_alerts"] == ["Return must be later than departure"]
    assert_persisted(result, report_dir)


@pytest.mark.parametrize("terminal", ["SEARCH_ERROR", "UNRECOGNIZED", "SOMETHING_NEW"])
def test_footer_or_unrecognized_callback_is_not_rejection(browser, report_dir, helpers, terminal):
    helpers.terminal = terminal
    browser.alerts = [Element("please select", visible=False), Element("  ")]
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "INCONCLUSIVE"
    assert_persisted(result, report_dir)


@pytest.mark.parametrize("fault", ["bad_route", "bad_date", "prevented", "bad_callback_date", "departure_error"])
def test_unverified_form_never_submits(browser, report_dir, helpers, fault):
    setattr(helpers, fault, RuntimeError("Departure error") if fault == "departure_error" else True)
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "INCONCLUSIVE"
    assert not result["public_search_submitted"] and ("search",) not in browser.actions
    assert_persisted(result, report_dir)


@pytest.mark.parametrize("override", [{"authorized": False}, {"authorized": 1}, {"reviewer": " "},
                                     {"reviewer": None}, {"select_city": None}])
def test_invalid_authorization_and_helpers_raise_without_browser_actions(browser, report_dir, helpers, override):
    with pytest.raises(ValueError):
        capture(browser, report_dir, helpers, **override)
    assert browser.actions == [] and not list(report_dir.iterdir())


@pytest.mark.parametrize("change", [
    {"same_day_offset_days": 6}, {"same_day_offset_days": None}, {"same_day_offset_days": True},
    {"departure_offset_days": 0, "same_day_offset_days": 0},
    {"departure_offset_days": "7"}, {"return_offset_days": 9}, {"return_offset_days": True},
    {"origin_code": "../../DEL"}, {"origin_city": ""}, {"destination_code": "DEL"},
    {"trip_type": "One Way"}, {"same_day_submit_search": "yes"},
    {"base_url": "http://www.air.irctc.co.in/"},
    {"target_url": "https://www.air.irctc.co.in.evil.example/"},
    {"url": "https://user:secret@www.air.irctc.co.in/"},
    {"url": "https://www.air.irctc.co.in:444/"},
])
def test_invalid_source_rejected_before_actions(browser, report_dir, helpers, change):
    with pytest.raises(ValueError):
        capture(browser, report_dir, helpers, scope={**SCOPE, **change})
    assert browser.actions == [] and not list(report_dir.iterdir())


@pytest.mark.parametrize("case", ["../KEY-5-TC-001", "..\\KEY-5-TC-001", "C:\\bad", "", "KEY-5-TC-1.png"])
def test_case_paths_are_validated_before_actions(browser, report_dir, helpers, case):
    with pytest.raises(ValueError):
        subject.capture_same_day(browser, report_dir, case, SCOPE, authorized=True, reviewer="QA",
                                 select_city=helpers.select_city, set_date=helpers.set_date,
                                 ensure_route=helpers.ensure_route, observe_search=helpers.observe_search)
    assert browser.actions == []


def test_independent_observation_id_and_new_report_directory(browser, report_dir, helpers):
    observation_id = "KEY-5-SAMEDAY-001"
    destination = report_dir / "independent" / "discovery"
    result = subject.capture_same_day(
        browser, destination, observation_id, SCOPE, authorized=True, reviewer="QA",
        select_city=helpers.select_city, set_date=helpers.set_date,
        ensure_route=helpers.ensure_route, observe_search=helpers.observe_search,
    )
    assert result["case_id"] == observation_id
    assert all(name.startswith(observation_id + "-") for name in result["screenshots"])
    assert_persisted(result, destination)


def test_output_directory_collision_rejected_before_actions(browser, report_dir, helpers):
    (report_dir / "same-day-observation.json").mkdir()
    with pytest.raises(ValueError):
        capture(browser, report_dir, helpers)
    assert browser.actions == []


@pytest.mark.parametrize("url", ["http://www.air.irctc.co.in/", "https://evil.example/", "https://www.air.irctc.co.in/login"])
def test_unsafe_reset_redirect_stops_interactions(browser, report_dir, helpers, url):
    browser.reset_url = url
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "INCONCLUSIVE"
    assert all(action[0] in ("get", "screenshot") for action in browser.actions)
    assert_persisted(result, report_dir)


def test_unsafe_search_redirect_is_inconclusive(browser, report_dir, helpers):
    helpers.redirect = "https://unapproved.example/"
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "INCONCLUSIVE"
    assert_persisted(result, report_dir)


def test_browser_navigation_failure_retains_evidence(browser, report_dir, helpers):
    browser.reset_error = True
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "INCONCLUSIVE" and result["live_execution"] is True
    assert "Stacktrace" not in result["reason"]
    assert_persisted(result, report_dir)


def test_no_browser_persists_inconclusive(report_dir, helpers):
    result = capture(None, report_dir, helpers)
    assert result["outcome"] == "INCONCLUSIVE" and result["live_execution"] is False
    assert len(result["screenshot_errors"]) == 3 and not result["screenshots"]
    assert json.loads((report_dir / "same-day-observation.json").read_text()) == result


def test_screenshot_failure_does_not_override_observation(browser, report_dir, helpers):
    browser.screenshot_failure = True
    result = capture(browser, report_dir, helpers)
    assert result["outcome"] == "ACCEPTED"
    assert len(result["screenshot_errors"]) == 3 and not result["screenshots"]
    assert json.loads((report_dir / "same-day-observation.json").read_text()) == result
