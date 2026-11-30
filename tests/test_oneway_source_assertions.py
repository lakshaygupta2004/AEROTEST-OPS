"""Offline source-scope and public-boundary regression checks; no browser/network."""
from copy import deepcopy
import json
from pathlib import Path
from urllib.parse import urlencode

import pytest
from selenium.common.exceptions import NoSuchElementException, TimeoutException
from selenium.webdriver.common.by import By

from agent_platform.services import public_prebooking as prebooking


SCOPE = {
    "origin_code": "BOM", "destination_code": "DEL",
    "departure_offset_days": 3, "departure_date": "2026-11-30", "return_date": "",
    "passengers": {"adults": 2, "children": 1, "infants": 1},
    "travel_class": "Business", "fare_strategy": "FIRST_AVAILABLE",
    "source_dataset": "approved source row", "fallback_classes": ["Economy"],
}
FLIGHT = "Example Air\nEA-321\n09:10\nMumbai (BOM)\n11:25\nNew Delhi (DEL)\n2h 15m\n0 Stop\n₹ 6,500\nVIEW PRICES"


class Element:
    def __init__(self, text="", value="", *, shown=True, enabled=True, selected=False, click=None):
        self.text = text
        self.value = value
        self.shown = shown
        self.enabled = enabled
        self.selected = selected
        self.on_click = click
        self.clicks = 0
        self.children = {}
        self.attributes = {}
        self.rect = {"width": 300}

    def is_displayed(self):
        return self.shown

    def is_enabled(self):
        return self.enabled

    def is_selected(self):
        return self.selected

    def get_attribute(self, name):
        return self.value if name == "value" else self.attributes.get(name, "")

    def find_elements(self, by, selector):
        return self.children.get(selector, [])

    def find_element(self, by, selector):
        found = self.find_elements(by, selector)
        if not found:
            raise NoSuchElementException(selector)
        return found[0]

    def click(self):
        self.clicks += 1
        if self.on_click:
            self.on_click()


def results_driver(scope=None):
    scope = scope or SCOPE
    driver = Element()
    query = {
        "type": "O", "origin": scope["origin_code"], "destination": scope["destination_code"],
        "flight_depart_date": scope["departure_date"], "class": scope["travel_class"],
        "ADT": scope["passengers"]["adults"], "CHD": scope["passengers"]["children"],
        "INF": scope["passengers"]["infants"],
    }
    driver.current_url = "https://www.air.irctc.co.in/onewaytrip?" + urlencode(query)
    dom = {
        "stationFrom": "Mumbai (BOM)", "stationTo": "New Delhi (DEL)",
        "originDate": "30-11-2026", "returnDate": "",
        "noOfpaxEtc": f"{sum(scope['passengers'].values())} Traveller(s),{scope['travel_class']}",
    }
    driver.children = {f'[id="{key}"]': [Element(value=value)] for key, value in dom.items()}
    driver.children["One-Way"] = [Element(selected=True)]
    driver.children['label[for="One-Way"]'] = [Element("One Way")]
    return driver


def test_query_and_visible_results_are_independently_source_verified():
    check = prebooking._results_consistency(results_driver(), SCOPE)
    assert check["status"] == "PASS"
    assert check["observed"]["displayed_total"] == 4
    assert check["observed"]["displayed_class"] == "Business"
    assert check["observed"]["query"]["ADT"] == ["2"]
    assert check["observed"]["dom"]["One-Way"] is True


@pytest.mark.parametrize("fragment,replacement", [
    ("origin=BOM", "origin=MAA"), ("destination=DEL", "destination=BLR"),
    ("flight_depart_date=2026-11-30", "flight_depart_date=2026-12-01"),
    ("ADT=2", "ADT=1"), ("CHD=1", "CHD=0"), ("INF=1", "INF=0"),
    ("class=Business", "class=Economy"), ("type=O", "type=R"),
    ("type=O", "type=O&type=R"), ("type=O", "type=O&flight_return_date=2026-12-03"),
])
def test_query_mismatch_cannot_be_masked_by_correct_visible_form(fragment, replacement):
    driver = results_driver()
    driver.current_url = driver.current_url.replace(fragment, replacement)
    assert prebooking._results_consistency(driver, SCOPE)["status"] == "FAILED"


@pytest.mark.parametrize("identifier,value", [
    ("stationFrom", "Chennai (MAA)"), ("stationTo", "Bengaluru (BLR)"),
    ("originDate", "01-12-2026"), ("returnDate", "03-12-2026"),
    ("noOfpaxEtc", "3 Traveller(s),Business"),
    ("noOfpaxEtc", "4 Traveller(s),Economy"),
    ("noOfpaxEtc", "4 Traveller(s),Premium Economy"),
])
def test_correct_query_does_not_hide_visible_source_mismatch(identifier, value):
    driver = results_driver()
    driver.children[f'[id="{identifier}"]'][0].value = value
    assert prebooking._results_consistency(driver, SCOPE)["status"] == "FAILED"


@pytest.mark.parametrize("identifier", ["stationFrom", "stationTo", "originDate", "returnDate", "noOfpaxEtc"])
def test_source_requires_each_visible_results_control(identifier):
    driver = results_driver()
    driver.children[f'[id="{identifier}"]'][0].shown = False
    check = prebooking._results_consistency(driver, SCOPE)
    assert check["status"] == "BLOCKED_MISSING_CONTROLS"
    assert identifier in check["missing_controls"]


def test_one_way_checked_state_is_required_even_with_correct_query():
    driver = results_driver()
    driver.children["One-Way"][0].selected = False
    assert prebooking._results_consistency(driver, SCOPE)["status"] == "FAILED"


def test_styled_hidden_radio_needs_visible_label_and_checked_state():
    driver = results_driver()
    driver.children["One-Way"][0].shown = False
    assert prebooking._results_consistency(driver, SCOPE)["status"] == "PASS"
    driver.children['label[for="One-Way"]'] = []
    assert prebooking._results_consistency(driver, SCOPE)["status"] == "BLOCKED_MISSING_CONTROLS"


def flight_card(text, *, enabled=True):
    card = Element(text)
    card.children[prebooking._VIEW_PRICES] = [Element("VIEW PRICES", enabled=enabled)]
    return card


def test_first_available_walks_current_valid_eligible_inventory_in_render_order():
    driver = results_driver()
    first = FLIGHT.replace("EA-321", "XY-789").replace("6,500", "8,000")
    driver.children[prebooking.CARDS] = [
        flight_card("Loading"), flight_card(FLIGHT, enabled=False),
        flight_card(FLIGHT.replace("(BOM)", "(NMI)")),
        flight_card(first), flight_card(FLIGHT),
    ]
    eligible = prebooking._eligible_flights(driver, SCOPE)
    assert len(eligible) == 2
    assert prebooking._choose([item for item, _ in eligible], "FIRST_AVAILABLE")["flight"] == "XY-789"
    assert prebooking._choose([item for item, _ in eligible], "LOWEST_PRICE")["flight"] == "EA-321"
    driver.children[prebooking.CARDS].reverse()
    eligible = prebooking._eligible_flights(driver, SCOPE)
    assert prebooking._choose([item for item, _ in eligible], "FIRST_AVAILABLE")["flight"] == "EA-321"


def context_card(text):
    card = Element("₹ 6500 (2 Adults, 1 Child, 1 Infant)\nREGULAR\nBOOK NOW")
    card.children["./ancestor::*[contains(concat(' ',normalize-space(@class),' '),' modal-content ')][1]"] = [Element(text)]
    return card


CONTEXT = "Mumbai (BOM) New Delhi (DEL)\nEA-321\nBusiness\n₹ 6500 (2 Adults, 1 Child, 1 Infant)\nREGULAR\nBOOK NOW"


def test_modal_context_requires_selected_flight_cabin_and_source_counts():
    check = prebooking._fare_context(context_card(CONTEXT), prebooking.parse_flight(FLIGHT), SCOPE)
    assert check["status"] == "PASS"
    assert check["observed"]["passenger_counts"] == {"adults": [2], "children": [1], "infants": [1]}


@pytest.mark.parametrize("old,new,mismatch", [
    ("EA-321", "XY-789", "flight_codes"),
    ("(BOM)", "(NMI)", "route"),
    ("Business", "Economy", "travel_class"),
    ("Business", "Premium Economy", "travel_class"),
    ("Business", "", "travel_class"),
    ("2 Adults", "1 Adult", "passengers.adults"),
    (", 1 Child", "", "passengers.children"),
    (", 1 Infant", "", "passengers.infants"),
])
def test_fare_context_mismatch_never_passes(old, new, mismatch):
    check = prebooking._fare_context(context_card(CONTEXT.replace(old, new)), prebooking.parse_flight(FLIGHT), SCOPE)
    assert check["status"] == "FAILED"
    assert mismatch in check["mismatches"]


def test_no_modal_context_is_blocked_not_guessed():
    assert prebooking._fare_context(Element(), prebooking.parse_flight(FLIGHT), SCOPE)["status"] == "BLOCKED_FARE_CONTEXT"


def test_modal_omitted_zero_categories_are_not_positive_count_inferences():
    scope = deepcopy(SCOPE)
    scope["passengers"] = {"adults": 1, "children": 0, "infants": 0}
    text = CONTEXT.replace("2 Adults, 1 Child, 1 Infant", "1 Adult")
    assert prebooking._fare_context(context_card(text), prebooking.parse_flight(FLIGHT), scope)["status"] == "PASS"
    assert prebooking._fare_context(context_card(text.replace("1 Adult", "")), prebooking.parse_flight(FLIGHT), scope)["status"] == "FAILED"


def login_dialog():
    dialog = Element("Login")
    dialog.children = {
        "input[placeholder='Enter User ID']": [Element()],
        'input[type="password"]': [Element()],
        ".//button[normalize-space(.)='Login']": [Element("Login")],
    }
    return dialog


def test_login_checks_exact_scoped_blank_controls_without_clicking_submit():
    dialog = login_dialog()
    assert prebooking._login_controls(dialog)["status"] == "PASS"
    assert all(element.clicks == 0 for elements in dialog.children.values() for element in elements)


@pytest.mark.parametrize("selector", ["input[placeholder='Enter User ID']", 'input[type="password"]', ".//button[normalize-space(.)='Login']"])
@pytest.mark.parametrize("condition", ["missing", "hidden", "duplicate"])
def test_login_requires_specific_controls_inside_dialog(selector, condition):
    dialog = login_dialog()
    if condition == "missing":
        dialog.children[selector] = []
    elif condition == "hidden":
        dialog.children[selector][0].shown = False
    else:
        dialog.children[selector].append(Element())
    with pytest.raises(prebooking._Blocked, match="Login dialog"):
        prebooking._login_controls(dialog)


def test_login_submit_must_be_enabled_but_never_clicked():
    dialog = login_dialog()
    dialog.children[".//button[normalize-space(.)='Login']"][0].enabled = False
    with pytest.raises(prebooking._Blocked):
        prebooking._login_controls(dialog)


@pytest.mark.parametrize("selector", ["input[placeholder='Enter User ID']", 'input[type="password"]'])
def test_populated_login_controls_stop_without_authentication(selector):
    dialog = login_dialog()
    dialog.children[selector][0].value = "unexpected-browser-autofill"
    with pytest.raises(ValueError, match="populated"):
        prebooking._login_controls(dialog)
    assert all(element.clicks == 0 for elements in dialog.children.values() for element in elements)


class ImmediateWait:
    def __init__(self, driver, *args, **kwargs):
        self.driver = driver

    def until(self, predicate):
        result = predicate(self.driver)
        if not result:
            raise TimeoutException("offline condition not satisfied")
        return result


class OfflineDriver(Element):
    def __init__(self):
        super().__init__()
        source = results_driver()
        self.current_url = source.current_url
        self.children = source.children
        self.actions = []
        self.modal_open = False
        self.login_open = False
        self.no_fares = False
        self.context_override = None
        self.selected = None
        self.cards = [flight_card(FLIGHT), flight_card(FLIGHT.replace("EA-321", "EA-999").replace("6,500", "7,000"))]
        for card in self.cards:
            card.children[prebooking._VIEW_PRICES][0].on_click = lambda card=card: self.open_fares(card)
        self.children['.right-searchbartop a'] = [Element("Price", click=self.sort)]
        checkbox = Element()
        checkbox.attributes["id"] = "airline1"
        self.children['input[id^="airline"]'] = [checkbox]
        self.children['label[for="airline1"]'] = [Element("Example Air")]
        self.children['label[for="0"]'] = [Element("0")]
        self.children['.ui-slider-handle.right-cursor'] = [Element()]
        self.children['.ui-slider'] = [Element()]
        self.children['slider-maxvalue'] = [Element(value="20000")]
        self.children['slider-minvalue'] = [Element(value="0")]
        self.dialog = login_dialog()
        self.dialog.children['button.close, [aria-label="Close"], .close'] = [Element("Close", click=self.close_login)]
        self.fares = [Element("₹ 9000 (2 Adults, 1 Child, 1 Infant)\nFLEX\nBOOK NOW"),
                      Element("₹ 8000 (2 Adults, 1 Child, 1 Infant)\nSAVER\nBOOK NOW")]
        for card in self.fares:
            card.children[prebooking._BOOK_NOW] = [Element("BOOK NOW", click=self.open_login)]

    def find_elements(self, by, selector):
        if selector == prebooking.CARDS:
            return self.cards
        if selector == prebooking.FARES:
            return self.fares if self.modal_open and not self.no_fares else []
        if selector == '.modal-content, [role="alert"]':
            return [Element("Fare not available")] if self.no_fares == "unavailable" else []
        if selector == '[role="dialog"], .modal.show, .modal.in, [class*="login-popup"]':
            return [self.dialog] if self.login_open else []
        if by == By.XPATH and selector.startswith("//p["):
            return [Element()]
        return super().find_elements(by, selector)

    def sort(self):
        self.cards.reverse()

    def open_fares(self, card):
        self.actions.append("VIEW PRICES")
        self.modal_open = True
        self.selected = prebooking.parse_flight(card.text)
        text = CONTEXT.replace("EA-321", self.selected["flight"])
        if self.context_override is not None:
            text = self.context_override
        for fare in self.fares:
            fare.children["./ancestor::*[contains(concat(' ',normalize-space(@class),' '),' modal-content ')][1]"] = [Element(text)] if text else []

    def open_login(self):
        self.actions.append("BOOK NOW")
        self.login_open = True

    def close_login(self):
        self.actions.append("CLOSE")
        self.login_open = False

    def execute_script(self, script, *args):
        assert '.click()' not in script

    def set_window_size(self, *args):
        pass

    def save_screenshot(self, filename):
        Path(filename).write_bytes(b"offline screenshot evidence")
        return True


class OfflineActions:
    def __init__(self, driver):
        self.driver = driver

    def drag_and_drop_by_offset(self, element, distance, vertical):
        self.driver.children['slider-maxvalue'][0].value = "10000" if distance < 0 else "20000"
        return self

    def perform(self):
        pass


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.setattr(prebooking, "WebDriverWait", ImmediateWait)
    monkeypatch.setattr(prebooking, "ActionChains", OfflineActions)
    return OfflineDriver()


def inspect(driver, report_dir, scope=SCOPE):
    return prebooking.inspect_public_prebooking(driver, report_dir, "KEY-3-TC-001", authorized=True, reviewer="Approved reviewer", scope=scope)


@pytest.mark.parametrize("strategy,fare", [("FIRST_AVAILABLE", "FLEX"), ("LOWEST_PRICE", "SAVER")])
def test_offline_full_public_flow_strategy_and_no_submit(offline, tmp_path, strategy, fare):
    scope = deepcopy(SCOPE)
    scope["fare_strategy"] = strategy
    result = inspect(offline, tmp_path, scope)
    assert result["status"] == "PASS"
    assert result["selected_fare"]["name"] == fare
    assert result["checks"]["results_consistency"]["status"] == "PASS"
    assert result["checks"]["fare_context"]["status"] == "PASS"
    assert result["checks"]["popup_close_restores_results"]["fare_retention"] == "NOT_CHECKED"
    assert offline.actions == ["VIEW PRICES", "BOOK NOW", "CLOSE"]
    assert offline.dialog.children[".//button[normalize-space(.)='Login']"][0].clicks == 0
    assert not any(result[key] for key in ("credentials_entered", "passenger_details_entered", "authentication_submitted", "booking_submitted", "payment_submitted"))
    assert json.loads((tmp_path / "public-prebooking.json").read_text())["status"] == "PASS"


FILTER_CHECKS = {"price_sort", "airline_filter", "stops_filter", "departure_filter", "arrival_filter", "price_filter"}
CORE_CHECKS = {"results_consistency", "flight_details", "flight_selection", "fare_cards", "fare_context", "login_popup", "popup_close_restores_results"}
CORE_SCREENSHOTS = {"results-details", "fares", "login-popup", "results-restored"}


@pytest.mark.parametrize("strategy", ["FIRST_AVAILABLE", "LOWEST_PRICE"])
@pytest.mark.parametrize("card_count", [1, 2])
def test_core_only_scope_never_accesses_filters_or_sort(offline, tmp_path, monkeypatch, strategy, card_count):
    scope = deepcopy(SCOPE)
    scope.update(check_results_filters=False, fare_strategy=strategy)
    offline.cards = list(reversed(offline.cards))[:card_count]
    find_elements = offline.find_elements

    def without_filters(by, selector):
        assert not any(part in selector for part in (
            "right-searchbartop", "airline", 'label[for="0"]', "//p[", "slider",
        )), f"Filter or sort control accessed: {selector}"
        return find_elements(by, selector)

    def no_drag(*args, **kwargs):
        pytest.fail("Filter drag must not be constructed in core-only mode")

    monkeypatch.setattr(offline, "find_elements", without_filters)
    monkeypatch.setattr(prebooking, "ActionChains", no_drag)
    expected = prebooking._choose([prebooking.parse_flight(card.text) for card in offline.cards], strategy)
    result = inspect(offline, tmp_path, scope)
    assert result["status"] == "PASS"
    assert set(result["checks"]) == CORE_CHECKS
    assert set(result["not_requested"]) == FILTER_CHECKS
    assert set(result["screenshots"]) == {f"KEY-3-TC-001-{suffix}.png" for suffix in CORE_SCREENSHOTS}
    assert "filter_interaction_methods" not in result
    assert result["selected_flight"] == expected
    assert offline.actions == ["VIEW PRICES", "BOOK NOW", "CLOSE"]
    saved = json.loads((tmp_path / "public-prebooking.json").read_text())
    assert saved["not_requested"] == result["not_requested"]
    assert set(saved["checks"]) == CORE_CHECKS


@pytest.mark.parametrize("mode", ["legacy", "default", "explicit_true"])
def test_filter_checks_remain_default_with_six_screenshots(offline, tmp_path, mode):
    scope = None if mode == "legacy" else deepcopy(SCOPE)
    if mode == "explicit_true":
        scope["check_results_filters"] = True
    result = inspect(offline, tmp_path, scope)
    assert result["status"] == "PASS"
    expected = CORE_CHECKS | FILTER_CHECKS
    if mode == "legacy":
        expected = expected - {"results_consistency"}
    assert set(result["checks"]) == expected
    assert "not_requested" not in result
    assert result["filter_interaction_methods"]
    assert set(result["screenshots"]) == {
        f"KEY-3-TC-001-{suffix}.png" for suffix in CORE_SCREENSHOTS | {"airline-filter", "price-filter"}
    }


def test_legacy_scope_preserves_metadata_and_default_strategy(offline, tmp_path):
    result = inspect(offline, tmp_path, None)
    assert result["status"] == "PASS"
    assert result["scope"] == "Public Results, dynamic fare inspection, login popup open/close only"
    assert "source_scope" not in result
    assert "results_consistency" not in result["checks"]
    assert result["checks"]["fare_cards"]["strategy"] == "LOWEST_PRICE"


@pytest.mark.parametrize("mode,status", [("empty", "BLOCKED_NO_INVENTORY"), ("no_fares", "BLOCKED_NO_FARES"),
    ("unavailable", "BLOCKED_FARE_UNAVAILABLE"), ("context", "BLOCKED_FARE_CONTEXT"),
    ("price_sort", "BLOCKED_MISSING_CONTROLS"), ("login", "BLOCKED_MISSING_CONTROLS")])
def test_blocked_states_persist_screenshot_and_never_pass(offline, tmp_path, mode, status):
    if mode == "empty":
        offline.cards = []
    elif mode in {"no_fares", "unavailable"}:
        offline.no_fares = "unavailable" if mode == "unavailable" else True
    elif mode == "context":
        offline.context_override = ""
    elif mode == "price_sort":
        offline.children['.right-searchbartop a'] = []
    else:
        offline.dialog.children[".//button[normalize-space(.)='Login']"] = []
    result = inspect(offline, tmp_path)
    assert result["status"] == status
    assert "KEY-3-TC-001-prebooking-blocked.png" in result["screenshots"]
    assert (tmp_path / "KEY-3-TC-001-prebooking-blocked.png").is_file()
    assert json.loads((tmp_path / "public-prebooking.json").read_text())["status"] == status
    if mode != "login":
        assert "BOOK NOW" not in offline.actions


@pytest.mark.parametrize("context", [CONTEXT.replace("Business", "Economy"), CONTEXT.replace("2 Adults", "1 Adult"), CONTEXT.replace("EA-321", "XX-123")])
def test_context_mismatch_stops_before_book_now_and_keeps_evidence(offline, tmp_path, context):
    offline.context_override = context
    with pytest.raises(ValueError, match="fare_context"):
        inspect(offline, tmp_path)
    result = json.loads((tmp_path / "public-prebooking.json").read_text())
    assert result["status"] == "FAILED"
    assert result["checks"]["fare_context"]["status"] == "FAILED"
    assert "BOOK NOW" not in offline.actions
    assert result["screenshots"]


def test_source_mismatch_stops_before_any_flight_action(offline, tmp_path):
    offline.children['[id="noOfpaxEtc"]'][0].value = "4 Traveller(s),Economy"
    with pytest.raises(ValueError, match="results_consistency"):
        inspect(offline, tmp_path)
    assert offline.actions == []
    assert json.loads((tmp_path / "public-prebooking.json").read_text())["status"] == "FAILED"


def test_boundary_is_rechecked_after_fare_click_before_other_actions(offline, tmp_path):
    def drift():
        offline.current_url = "https://www.air.irctc.co.in/payment"
    for card in offline.cards:
        card.children[prebooking._VIEW_PRICES][0].on_click = drift
    with pytest.raises(ValueError, match="one-way public Results"):
        inspect(offline, tmp_path)
    assert "BOOK NOW" not in offline.actions


@pytest.mark.parametrize("url", ["https://user@www.air.irctc.co.in/onewaytrip", "https://www.air.irctc.co.in:444/onewaytrip", "https://www.air.irctc.co.in/onewaytrip/extra"])
def test_exact_public_url_boundary_precedes_dom_access(tmp_path, url):
    driver = Element()
    driver.current_url = url
    with pytest.raises(ValueError, match="one-way public Results"):
        inspect(driver, tmp_path)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("text", ["₹ 0\nREGULAR\nBOOK NOW", "₹ 6500 (1 Adult)\nBaggage per pax\n7 Kg Cabin Baggage\nBOOK NOW", "₹ 6500\nBOOK NOW"])
def test_fare_requires_positive_price_and_actual_name_not_policy_text(text):
    with pytest.raises(ValueError):
        prebooking.parse_fare(text)


def test_modal_numeric_date_is_not_a_flight_code_and_fare_name_is_not_cabin():
    selected = prebooking.parse_flight(FLIGHT)
    assert prebooking._fare_context(context_card(CONTEXT + "\n30-11-2026"), selected, SCOPE)["status"] == "PASS"
    text = CONTEXT.replace("Business", "Business Flex Fare")
    assert "travel_class" in prebooking._fare_context(context_card(text), selected, SCOPE)["mismatches"]


def test_every_selected_segment_code_is_required_in_modal():
    selected = prebooking.parse_flight(FLIGHT + "\nEA-654")
    assert prebooking._fare_context(context_card(CONTEXT), selected, SCOPE)["status"] == "FAILED"
    assert prebooking._fare_context(context_card(CONTEXT + "\nEA-654"), selected, SCOPE)["status"] == "PASS"


@pytest.mark.parametrize("all_unavailable", [False, True])
def test_explicitly_unavailable_fare_is_never_selected(offline, tmp_path, all_unavailable):
    offline.fares[0].text = "FLEX\nSold out"
    if all_unavailable:
        offline.fares[1].text = "SAVER\nFare not available"
    result = inspect(offline, tmp_path)
    assert result["status"] == ("BLOCKED_FARE_UNAVAILABLE" if all_unavailable else "PASS")
    if all_unavailable:
        assert "BOOK NOW" not in offline.actions
    else:
        assert result["selected_fare"]["name"] == "SAVER"
        assert result["checks"]["fare_cards"]["unavailable_count"] == 1


@pytest.mark.parametrize("text", ["₹ 0\nFLEX\nBOOK NOW", "₹ 9000\nBOOK NOW"])
def test_invalid_visible_fare_cannot_be_ignored_for_cheaper_valid_fare(offline, tmp_path, text):
    offline.fares[0].text = text
    with pytest.raises(ValueError, match="Every rendered fare"):
        inspect(offline, tmp_path)
    assert "BOOK NOW" not in offline.actions
    result = json.loads((tmp_path / "public-prebooking.json").read_text())
    assert result["status"] == "FAILED"
    assert "KEY-3-TC-001-fares.png" in result["screenshots"]


@pytest.mark.parametrize("change", ["url", "selected_flight"])
def test_close_requires_same_results_url_and_selected_flight(offline, tmp_path, change):
    def close_and_change():
        offline.close_login()
        if change == "url":
            offline.current_url += "&changed=1"
        else:
            offline.cards[0].text = offline.cards[0].text.replace("EA-321", "XY-444")
    offline.dialog.children['button.close, [aria-label="Close"], .close'][0].on_click = close_and_change
    with pytest.raises(ValueError):
        inspect(offline, tmp_path)
    result = json.loads((tmp_path / "public-prebooking.json").read_text())
    assert result["status"] == "FAILED"
    assert "popup_close_restores_results" not in result["checks"]


@pytest.mark.parametrize("key,value", [
    ("fare_strategy", "HARDCODED"), ("return_date", "2026-12-05"),
    ("origin_code", "BOM OR DEL"), ("departure_date", "30-11-2026"),
    ("travel_class", "Unknown"),
    ("passengers", {"adults": 1, "children": 0, "infants": 2}),
])
def test_invalid_source_scope_is_rejected_before_any_dom_action(tmp_path, key, value):
    scope = deepcopy(SCOPE)
    scope[key] = value
    with pytest.raises(ValueError):
        inspect(results_driver(), tmp_path, scope)
    assert not list(tmp_path.iterdir())
