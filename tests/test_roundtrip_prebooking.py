"""Offline DOM/action contract tests; no browser, credentials or network calls."""
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By

from agent_platform.services import roundtrip_prebooking as subject


SCOPE = {"trip_type": "Round Trip", "fare_strategy": "FIRST_AVAILABLE", "origin_code": "DEL",
         "destination_code": "BOM", "passengers": {"adults": 1, "children": 1, "infants": 0},
         "travel_class": "Economy", "departure_date": "2026-11-30", "return_date": "2026-12-03"}
CASE = "KEY-2-TC-001"
ONWARD = "IX-1979/IX-1262\n06:05\nDEL\n16:30\nBOM\n₹ 13806\n(Partially Refundable)\n1 Stop"
RETURN = "SG-613\n12:05\nBOM\n14:30\nDEL\n₹ 12500\n(Partially Refundable)\n0 Stop"
FARE = "₹ 13806\n(1 Adult + 1 Child )\nVALUE\nBaggage allowance"


def url(scope=None):
    source = SCOPE if scope is None else scope
    return "https://www.air.irctc.co.in/roundtrip?" + urlencode({
        "type": "R", "origin": source["origin_code"], "destination": source["destination_code"],
        "flight_depart_date": source["departure_date"], "flight_return_date": source["return_date"],
        "ADT": source["passengers"]["adults"], "CHD": source["passengers"]["children"],
        "INF": source["passengers"]["infants"], "class": source["travel_class"]})


class Element:
    def __init__(self, text="", *, attrs=None, visible=True, enabled=True, selected=False, action=None):
        self.text = text
        self.attrs = attrs or {}
        self.visible, self.enabled, self.selected = visible, enabled, selected
        self.action = action
        self.children = {}
        self.parent = None

    def get_attribute(self, key):
        return self.attrs.get(key)

    def is_displayed(self):
        return self.visible

    def is_enabled(self):
        return self.enabled

    def is_selected(self):
        return self.selected

    def find_elements(self, by, selector):
        assert by == By.CSS_SELECTOR
        return self.children.get(selector, [])

    def find_element(self, by, selector):
        assert by == By.XPATH and "ancestor::" in selector
        return self.parent

    def click(self):
        assert self.visible and self.enabled
        if self.action:
            self.action()


class ImmediateWait:
    def __init__(self, driver, *args, **kwargs):
        self.driver = driver

    def until(self, predicate):
        value = predicate(self.driver)
        if not value:
            raise TimeoutException("Offline condition did not become true. Stacktrace: omitted")
        return value


class Browser(Element):
    def __init__(self):
        super().__init__()
        self.current_url = url()
        for selector, value in {"#stationFrom": "New Delhi (DEL)", "#stationTo": "Mumbai (BOM)",
                                "#originDate": "30-11-2026", "#returnDate": "03-12-2026",
                                "#noOfpaxEtc": "2 Traveller(s) ,Economy"}.items():
            self.children[selector] = [Element(attrs={"value": value})]
        self.children["#Round-Trip"] = [Element(attrs={"type": "radio"}, selected=True)]
        self.stage = "results"
        self.actions = []
        self.snapshots = []
        self.scripts = []
        self.labels = []
        self.radios = {leg: [] for leg in subject.RADIOS}
        self.add_flight("onward", ONWARD, "out-dynamic-73")
        self.add_flight("onward", ONWARD.replace("IX-1979/IX-1262", "6E-882").replace("13806", "9000"), "out-dynamic-95")
        self.add_flight("return", RETURN, "back-dynamic-22")
        self.add_flight("return", RETURN.replace("SG-613", "AI-123").replace("12500", "9500"), "back-dynamic-98")
        self.modals = {
            "onward": Element("FARE OPTIONS\nNew Delhi (DEL) Mumbai (BOM) | 30-Nov-2026\nIX-1979 IX-1262\nEconomy"),
            "return": Element("FARE OPTIONS\nMumbai (BOM) New Delhi (DEL) | 03-Dec-2026\nSG-613\nEconomy"),
        }
        for leg in self.modals:
            cards = [self.fare(leg, FARE, "fare-dynamic-48"),
                     self.fare(leg, FARE.replace("13806", "9000").replace("VALUE", "SAVER"), "fare-dynamic-99")]
            self.modals[leg].children[".cardFare"] = cards
        self.book = self.button("BOOK", "onward")
        self.continue_button = self.button("CONTINUE", "return")
        self.book_now = self.button("BOOK NOW", "login")
        self.modals["onward"].children["button"] = [self.continue_button]
        self.modals["return"].children["button"] = [self.book_now]
        self.login = Element("Please login")
        self.username = Element(attrs={"type": "text", "value": "", "placeholder": "Enter User ID"})
        self.password = Element(attrs={"type": "password", "value": ""})
        self.login.children["input"] = [self.username, self.password]
        self.login.children['input[placeholder="Enter User ID"]'] = [self.username]
        self.login.children['input[type="password"]'] = [self.password]
        self.login_submit = self.button("Login", "authentication-forbidden")
        self.login.children["button"] = [self.login_submit]
        self.close = self.button("Close", "results")
        self.login.children[subject.CLOSE] = [self.close]
        self.unavailable = None
        self.after_close = None

    def button(self, text, target):
        def action():
            self.actions.append(text)
            self.stage = target
            if text == "Close" and self.after_close:
                self.after_close()
        return Element(text, action=action)

    def add_flight(self, leg, text, identifier, *, visible=True, enabled=True):
        card = Element(text, visible=visible)
        card.children["img"] = [Element(attrs={"alt": text[:2], "title": "airline code"})]
        radio = Element(attrs={"id": identifier}, visible=False, enabled=enabled)
        radio.parent = card
        self.radios[leg].append(radio)
        def select():
            self.actions.append("itinerary:" + identifier)
            for other in self.radios[leg]:
                other.selected = other is radio
        self.labels.append(Element(attrs={"for": identifier}, action=select))
        return radio

    def fare(self, leg, text, identifier):
        card = Element(text)
        radio = Element(attrs={"id": identifier, "name": "moreFareDynamicAirline" + ("L" if leg == "onward" else "R")}, visible=False)
        def select():
            self.actions.append("fare:" + leg + ":" + identifier)
            radio.selected = True
        card.children['input[type="radio"]'] = [radio]
        card.children["label.custom-radio"] = [Element(attrs={"for": identifier}, action=select)]
        return card

    def find_elements(self, by, selector):
        assert by == By.CSS_SELECTOR
        if selector in subject.RADIOS.values():
            return self.radios[next(leg for leg, value in subject.RADIOS.items() if value == selector)]
        if selector == "label[for]":
            return self.labels
        if selector == "button":
            return [self.book]
        if selector == ".modal-content":
            return [self.modals[self.stage]] if self.stage in self.modals else []
        if selector == subject.DIALOGS:
            return [self.login] if self.stage == "login" else []
        if selector == subject.DIALOGS + ", .modal-content, [role='alert']":
            return [self.unavailable] if self.unavailable else []
        return super().find_elements(by, selector)

    def execute_script(self, script, element):
        self.scripts.append(script)
        assert "scrollIntoView" in script

    def save_screenshot(self, filename):
        path = Path(filename)
        self.snapshots.append(path.name)
        path.write_bytes(b"offline screenshot fixture")
        return True


@pytest.fixture
def report_dir():
    # Keep all test writes inside this project, never in OS temporary directories.
    path = Path(__file__).resolve().parent / (".roundtrip-prebooking-" + uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        shutil.rmtree(path)


@pytest.fixture
def browser(monkeypatch):
    monkeypatch.setattr(subject, "WebDriverWait", ImmediateWait)
    return Browser()


def inspect(browser, report_dir, **kwargs):
    args = {"authorized": True, "reviewer": "Reviewed by QA", "scope": deepcopy(SCOPE)}
    args.update(kwargs)
    return subject.inspect_roundtrip_prebooking(browser, report_dir, CASE, **args)


def persisted(report_dir):
    return json.loads((report_dir / "public-prebooking.json").read_text(encoding="utf-8"))


def assert_failure(browser, report_dir, match=None, **kwargs):
    with pytest.raises((ValueError, TimeoutException), match=match):
        inspect(browser, report_dir, **kwargs)
    result = persisted(report_dir)
    assert result["status"] == "FAILED"
    assert len(result["error"]) <= 500 and "Stacktrace" not in result["error"]
    assert CASE + "-prebooking-failure.png" in result["screenshots"]
    assert not result["authentication_submitted"] and not result["booking_submitted"]
    return result


def test_complete_public_roundtrip_contract_with_dynamic_native_identities(browser, report_dir):
    result = inspect(browser, report_dir)
    assert result == persisted(report_dir)
    assert result["status"] == "PASS" and result["evidence_classification"] == "LIVE"
    assert result["scope"] == SCOPE and result["reviewer"] == "Reviewed by QA"
    expected = {"results_consistency", "onward_itinerary", "return_itinerary", "onward_fares",
                "return_fares", "login_popup", "popup_close_restores_results"}
    assert set(result["checks"]) == expected
    assert all(value["status"] == "PASS" for value in result["checks"].values())
    suffixes = ["results-details", "itinerary-selection", "onward-fares", "fares", "login-popup", "results-restored"]
    assert list(result["screenshots"]) == [f"{CASE}-{suffix}.png" for suffix in suffixes]
    assert all(digest == hashlib.sha256((report_dir / name).read_bytes()).hexdigest()
               for name, digest in result["screenshots"].items())
    for flag in ("credentials_entered", "passenger_details_entered", "authentication_submitted", "booking_submitted", "payment_submitted"):
        assert result[flag] is False
    assert result["selected_itineraries"]["onward"]["flight_codes"] == ["IX-1979", "IX-1262"]
    assert result["selected_itineraries"]["return"]["origin_code"] == "BOM"
    assert result["selected_fares"]["onward"]["price"] == 13806  # First, not cheapest.
    assert browser.actions == ["itinerary:out-dynamic-73", "itinerary:back-dynamic-22", "BOOK",
                               "fare:onward:fare-dynamic-48", "CONTINUE", "fare:return:fare-dynamic-48", "BOOK NOW", "Close"]
    assert result["checks"]["popup_close_restores_results"]["fare_retention"] == "NOT_CHECKED"
    assert result["checks"]["results_consistency"]["rendered"] == {
        "origin": "New Delhi (DEL)", "destination": "Mumbai (BOM)", "departure_date": "30-11-2026",
        "return_date": "03-12-2026", "travellers_and_class": "2 Traveller(s) ,Economy",
        "round_trip_selected": True, "traveller_total": 2, "travel_class": "Economy",
        "expected_traveller_total": 2}
    popup = result["checks"]["login_popup"]
    assert popup["username_visible_and_blank"] and popup["password_visible_and_blank"]
    assert popup["login_button"] == {"text": "Login", "visible": True, "enabled": True, "clicked": False}
    assert "Login" not in browser.actions


@pytest.mark.parametrize("authorized,reviewer", [(False, "QA"), (1, "QA"), ("true", "QA"), (True, " "), (True, None)])
def test_authorization_fails_before_browser_or_files(report_dir, authorized, reviewer):
    with pytest.raises(ValueError, match="authorization"):
        inspect(None, report_dir, authorized=authorized, reviewer=reviewer)
    assert not list(report_dir.iterdir())


@pytest.mark.parametrize("identifier", ["../escape", "KEY-2/TC-001", "", None])
def test_case_identifier_cannot_escape(report_dir, identifier):
    with pytest.raises(ValueError, match="identifier"):
        subject.inspect_roundtrip_prebooking(None, report_dir, identifier, authorized=True, reviewer="QA", scope=SCOPE)
    assert not list(report_dir.iterdir())


@pytest.mark.parametrize("address", ["http://www.air.irctc.co.in/roundtrip", "https://evil.test/roundtrip",
    "https://www.air.irctc.co.in/onewaytrip", "https://www.air.irctc.co.in/booking",
    "https://www.air.irctc.co.in/roundtrip/", "https://www.air.irctc.co.in:444/roundtrip",
    "https://user@www.air.irctc.co.in/roundtrip", "https://www.air.irctc.co.in/roundtrip#payment"])
def test_only_exact_approved_public_results_boundary(report_dir, address):
    with pytest.raises(ValueError, match="approved"):
        inspect(SimpleNamespace(current_url=address), report_dir)
    assert not list(report_dir.iterdir())


@pytest.mark.parametrize("changes", [{"fare_strategy": "LOWEST_PRICE"}, {"trip_type": "One Way"},
    {"origin_code": "BOM"}, {"origin_code": "bad"}, {"passengers": {"adults": True, "children": 1, "infants": 0}},
    {"passengers": {"adults": 0, "children": 1, "infants": 0}}, {"travel_class": ""},
    {"departure_date": None}, {"return_date": "2026-11-29"}, {"departure_offset_days": 3}])
def test_invalid_source_scope_never_clicks(browser, report_dir, changes):
    scope = deepcopy(SCOPE)
    scope.update(changes)
    if "departure_offset_days" in changes:
        scope["departure_date"] = (date.today() + timedelta(days=4)).isoformat()
    assert_failure(browser, report_dir, scope=scope)
    assert browser.actions == []


def test_source_offsets_resolve_without_default_dates():
    scope = deepcopy(SCOPE)
    del scope["departure_date"], scope["return_date"]
    scope.update(departure_offset_days=3, return_offset_days=6)
    source = subject._source_scope(scope)
    assert source["departure_date"] == (date.today() + timedelta(days=3)).isoformat()
    assert source["return_date"] == (date.today() + timedelta(days=6)).isoformat()


@pytest.mark.parametrize("old,new", [("origin=DEL", "origin=BOM"), ("destination=BOM", "destination=DEL"),
    ("2026-11-30", "2026-12-01"), ("2026-12-03", "2026-12-04"), ("ADT=1", "ADT=2"),
    ("CHD=1", "CHD=0"), ("INF=0", "INF=1"), ("class=Economy", "class=Business"), ("type=R", "type=O")])
def test_url_must_match_every_source_dimension(browser, report_dir, old, new):
    browser.current_url = browser.current_url.replace(old, new)
    assert_failure(browser, report_dir, "source")
    assert browser.actions == []


def test_duplicate_query_parameter_rejected(browser, report_dir):
    browser.current_url += "&ADT=1"
    assert_failure(browser, report_dir, "source")
    assert browser.actions == []


def test_observable_roundtrip_parser_does_not_invent_airline_or_duration():
    flight = subject.parse_roundtrip_flight(ONWARD, "DEL", "BOM")
    assert flight["flight_codes"] == ["IX-1979", "IX-1262"]
    assert flight["departure"] == "06:05" and flight["arrival"] == "16:30"
    assert "duration" not in flight and "airline" not in flight


@pytest.mark.parametrize("text", [ONWARD.replace("13806", "0"), ONWARD.replace("06:05", "99:70"),
    ONWARD.replace("IX-1979/IX-1262", "Unknown"), ONWARD.replace("DEL", "MAA"), RETURN])
def test_bad_observable_details_and_reversed_leg_rejected(text):
    with pytest.raises(ValueError):
        subject.parse_roundtrip_flight(text, "DEL", "BOM")


@pytest.mark.parametrize("leg", ["onward", "return"])
def test_missing_leg_is_blocked_not_pass(browser, report_dir, leg):
    browser.radios[leg].clear()
    result = inspect(browser, report_dir)
    assert result["status"] == "BLOCKED_NO_INVENTORY" and result["reason"]
    assert result == persisted(report_dir) and result["screenshots"]
    assert not browser.actions and not result["checks"]


def test_inventory_iterates_past_invalid_hidden_and_disabled_entries(browser, report_dir):
    invalid = browser.add_flight("onward", "invalid", "invalid-first")
    hidden = browser.add_flight("onward", ONWARD, "hidden-first", visible=False)
    disabled = browser.add_flight("onward", ONWARD, "disabled-first", enabled=False)
    browser.radios["onward"] = [invalid, hidden, disabled] + browser.radios["onward"][:-3]
    result = inspect(browser, report_dir)
    assert result["selected_itineraries"]["onward"]["radio_id"] == "out-dynamic-73"


@pytest.mark.parametrize("leg", ["onward", "return"])
def test_entire_wrong_route_inventory_fails(browser, report_dir, leg):
    for radio in browser.radios[leg]:
        radio.parent.text = radio.parent.text.replace("BOM", "MAA")
    assert_failure(browser, report_dir, "directed route")
    assert "BOOK" not in browser.actions


def test_duplicate_flight_identity_cannot_be_chosen_by_index(browser, report_dir):
    browser.add_flight("onward", ONWARD, "duplicate-id")
    assert_failure(browser, report_dir, "ambiguous")
    assert not browser.actions


def test_reacquires_identity_after_inventory_reordering(browser, report_dir):
    old = browser.labels[0].action
    def reorder():
        old()
        browser.radios["onward"].reverse()
    browser.labels[0].action = reorder
    assert inspect(browser, report_dir)["status"] == "PASS"


@pytest.mark.parametrize("problem", ["missing_label", "unchanged_radio", "duplicate_book", "wrong_book", "disabled_book"])
def test_bad_native_selection_or_book_control_stops(browser, report_dir, problem):
    if problem == "missing_label":
        browser.labels.pop(0)
    elif problem == "unchanged_radio":
        browser.labels[0].action = None
    elif problem == "duplicate_book":
        original = browser.find_elements
        browser.find_elements = lambda by, selector: [browser.book, Element("BOOK")] if selector == "button" else original(by, selector)
    elif problem == "wrong_book":
        browser.book.text = "BOOK NOW"
    else:
        browser.book.enabled = False
    assert_failure(browser, report_dir)
    assert "BOOK" not in browser.actions


@pytest.mark.parametrize("leg", ["onward", "return"])
@pytest.mark.parametrize("part", ["route", "date", "flight", "class", "counts", "price", "name", "duplicate"])
def test_fare_must_match_source_and_selected_leg(browser, report_dir, leg, part):
    modal = browser.modals[leg]
    cards = modal.children[".cardFare"]
    if part == "route":
        modal.text = modal.text.replace("BOM", "MAA")
    elif part == "date":
        modal.text = modal.text.replace("2026", "2025")
    elif part == "flight":
        modal.text = modal.text.replace("IX-1262" if leg == "onward" else "SG-613", "AI-999")
    elif part == "class":
        modal.text = modal.text.replace("Economy", "Business")
    elif part == "counts":
        cards[1].text = cards[1].text.replace("1 Child", "2 Children")
    elif part == "price":
        cards[1].text = cards[1].text.replace("9000", "0")
    elif part == "name":
        cards[1].text = "₹ 9000\n1 Adult + 1 Child"
    else:
        cards.append(browser.fare(leg, FARE, "duplicate-fare"))
    assert_failure(browser, report_dir)
    assert "BOOK NOW" not in browser.actions


def test_continue_must_belong_to_verified_fare_modal(browser, report_dir):
    browser.modals["onward"].children["button"] = []
    original = browser.find_elements
    browser.find_elements = lambda by, selector: [browser.book, browser.continue_button] if selector == "button" else original(by, selector)
    assert_failure(browser, report_dir, "CONTINUE")
    assert "CONTINUE" not in browser.actions


@pytest.mark.parametrize("stage", ["results", "onward", "return"])
def test_explicit_fare_unavailable_is_blocked_with_evidence(browser, report_dir, stage):
    if stage == "results":
        browser.unavailable = Element("Fare is not available")
    else:
        button = browser.book if stage == "onward" else browser.continue_button
        original = button.action
        def unavailable():
            original()
            browser.unavailable = Element("Fares unavailable")
        button.action = unavailable
    result = inspect(browser, report_dir)
    assert result["status"] == "BLOCKED_FARE_UNAVAILABLE" and result["reason"]
    assert result == persisted(report_dir) and result["screenshots"]
    assert "BOOK NOW" not in browser.actions


def test_disabled_fares_block_without_fabricating_pass(browser, report_dir):
    for card in browser.modals["onward"].children[".cardFare"]:
        card.children['input[type="radio"]'][0].enabled = False
    assert inspect(browser, report_dir)["status"] == "BLOCKED_FARE_UNAVAILABLE"
    assert "CONTINUE" not in browser.actions


@pytest.mark.parametrize("bad", ["username", "password", "missing_username", "missing_close"])
def test_login_never_types_or_submits(browser, report_dir, bad):
    if bad in {"username", "password"}:
        getattr(browser, bad).attrs["value"] = "prepopulated"
    elif bad == "missing_username":
        browser.login.children["input"] = [browser.password]
    else:
        browser.login.children[subject.CLOSE] = []
    result = assert_failure(browser, report_dir)
    assert browser.actions[-1] == "BOOK NOW"
    assert result["credentials_entered"] is False
    assert result["authentication_submitted"] is False


@pytest.mark.parametrize("change", ["url", "details", "checked", "id"])
def test_close_requires_same_results_and_both_checked_identities(browser, report_dir, change):
    def mutate():
        radio = browser.radios["return"][0]
        if change == "url":
            browser.current_url = "https://www.air.irctc.co.in/booking"
        elif change == "details":
            radio.parent.text = RETURN.replace("12500", "13000")
        elif change == "checked":
            radio.selected = False
        else:
            radio.attrs["id"] = "replacement-id"
    browser.after_close = mutate
    result = assert_failure(browser, report_dir)
    assert "popup_close_restores_results" not in result["checks"]
    assert browser.actions.count("BOOK NOW") == 1


def test_navigation_before_book_now_is_rejected(browser, report_dir):
    original = browser.modals["return"].children[".cardFare"][0].children["label.custom-radio"][0].action
    def mutate():
        original()
        browser.current_url = "https://www.air.irctc.co.in/payment"
    browser.modals["return"].children[".cardFare"][0].children["label.custom-radio"][0].action = mutate
    assert_failure(browser, report_dir, "approved")
    assert "BOOK NOW" not in browser.actions


@pytest.mark.parametrize("selector", ["#stationFrom", "#stationTo", "#originDate", "#returnDate", "#noOfpaxEtc"])
@pytest.mark.parametrize("problem", ["missing", "hidden", "duplicate", "empty"])
def test_results_requires_unique_visible_populated_fields(browser, report_dir, selector, problem):
    controls = browser.children[selector]
    if problem == "missing":
        controls.clear()
    elif problem == "hidden":
        controls[0].visible = False
    elif problem == "duplicate":
        controls.append(Element(attrs=controls[0].attrs.copy()))
    else:
        controls[0].attrs["value"] = ""
    result = assert_failure(browser, report_dir, "Results")
    assert "results_consistency" not in result["checks"]
    assert browser.actions == []


@pytest.mark.parametrize("selector,value", [
    ("#stationFrom", "Chennai (MAA)"), ("#stationFrom", "New Delhi (DEL) Mumbai (BOM)"),
    ("#stationTo", "New Delhi (DEL)"), ("#originDate", "01-12-2026"),
    ("#returnDate", "04-12-2026"), ("#originDate", "2026-11-30"),
    ("#returnDate", "3-12-2026"), ("#noOfpaxEtc", "3 Traveller(s) ,Economy"),
    ("#noOfpaxEtc", "2 Traveller(s) ,Business"), ("#noOfpaxEtc", "2 Traveller(s)"),
    ("#noOfpaxEtc", "Economy"), ("#noOfpaxEtc", "2 Traveller(s) ,Economy Business")])
def test_results_dom_mismatch_fails_even_when_url_matches_source(browser, report_dir, selector, value):
    browser.children[selector][0].attrs["value"] = value
    result = assert_failure(browser, report_dir, "Results")
    assert "results_consistency" not in result["checks"]
    assert value in result["observed_results"].values()
    assert not browser.actions


@pytest.mark.parametrize("problem", ["missing", "unchecked", "wrong_type", "duplicate"])
def test_results_round_trip_must_still_be_selected(browser, report_dir, problem):
    controls = browser.children["#Round-Trip"]
    if problem == "missing":
        controls.clear()
    elif problem == "unchecked":
        controls[0].selected = False
    elif problem == "wrong_type":
        controls[0].attrs["type"] = "text"
    else:
        controls.append(Element(attrs={"type": "radio"}, selected=True))
    result = assert_failure(browser, report_dir, "Round Trip")
    assert result["observed_results"]["round_trip_selected"] is False
    assert "results_consistency" not in result["checks"] and not browser.actions


@pytest.mark.parametrize("counts,total", [({"adults": 2, "children": 0, "infants": 0}, 2),
                                         ({"adults": 2, "children": 1, "infants": 1}, 4)])
def test_rendered_total_uses_all_source_passenger_categories(browser, counts, total):
    source = subject._source_scope({**SCOPE, "passengers": counts})
    browser.children["#noOfpaxEtc"][0].attrs["value"] = f"{total} Traveller(s) ,Economy"
    observed = {}
    subject._validate_results_fields(browser, source, observed)
    assert observed["traveller_total"] == observed["expected_traveller_total"] == total


def test_results_fields_support_second_source_route_without_hardcoded_airports(browser):
    source = subject._source_scope({**SCOPE, "origin_code": "MAA", "destination_code": "HYD",
                                   "passengers": {"adults": 2, "children": 0, "infants": 0}})
    browser.children["#stationFrom"][0].attrs["value"] = "Chennai (MAA)"
    browser.children["#stationTo"][0].attrs["value"] = "Hyderabad (HYD)"
    observed = {}
    subject._validate_results_fields(browser, source, observed)
    assert observed["origin"] == "Chennai (MAA)" and observed["destination"] == "Hyderabad (HYD)"
    assert observed["traveller_total"] == 2


@pytest.mark.parametrize("problem", ["missing", "hidden", "duplicate", "unrelated_text", "wrong_type"])
def test_login_requires_specific_visible_user_id_not_generic_text(browser, report_dir, problem):
    selector = 'input[placeholder="Enter User ID"]'
    if problem == "missing":
        browser.login.children[selector] = []
    elif problem == "hidden":
        browser.username.visible = False
    elif problem == "duplicate":
        browser.login.children[selector].append(Element(attrs=browser.username.attrs.copy()))
    elif problem == "unrelated_text":
        browser.login.children[selector] = []
        browser.username.attrs["placeholder"] = "Captcha"
    else:
        browser.username.attrs["type"] = "number"
    result = assert_failure(browser, report_dir, "User ID")
    assert "login_popup" not in result["checks"]
    assert browser.actions[-1] == "BOOK NOW" and "Login" not in browser.actions


@pytest.mark.parametrize("problem", ["missing", "hidden", "disabled", "wrong_text", "duplicate", "header_only"])
def test_login_requires_exact_visible_enabled_dialog_login_button(browser, report_dir, problem):
    if problem in {"missing", "header_only"}:
        browser.login.children["button"] = []
        if problem == "header_only":
            original = browser.find_elements
            browser.find_elements = lambda by, selector: [browser.book, browser.login_submit] if selector == "button" else original(by, selector)
    elif problem == "hidden":
        browser.login_submit.visible = False
    elif problem == "disabled":
        browser.login_submit.enabled = False
    elif problem == "wrong_text":
        browser.login_submit.text = "Login help"
    else:
        browser.login.children["button"].append(Element("Login"))
    result = assert_failure(browser, report_dir, "Login")
    assert "login_popup" not in result["checks"]
    assert browser.actions[-1] == "BOOK NOW" and "Login" not in browser.actions


@pytest.mark.parametrize("problem", ["missing", "hidden", "nonblank"])
def test_login_still_requires_visible_blank_password(browser, report_dir, problem):
    if problem == "missing":
        browser.login.children['input[type="password"]'] = []
    elif problem == "hidden":
        browser.password.visible = False
    else:
        browser.password.attrs["value"] = "unexpected"
    result = assert_failure(browser, report_dir)
    assert "login_popup" not in result["checks"] and "Login" not in browser.actions


def test_failed_screenshot_still_persists_bounded_error(browser, report_dir):
    browser.save_screenshot = lambda _: False
    with pytest.raises(ValueError, match="Screenshot"):
        inspect(browser, report_dir)
    result = persisted(report_dir)
    assert result["status"] == "FAILED" and "screenshot_error" in result
    assert not browser.actions
