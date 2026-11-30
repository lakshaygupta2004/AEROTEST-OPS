from unittest.mock import Mock

import pytest
from selenium.common.exceptions import StaleElementReferenceException

from agent_platform.services.locator_verification import verify_observed_element


URL = "https://www.air.irctc.co.in/"


def observed(attributes=None):
    element = Mock()
    element.get_dom_attribute.side_effect = lambda name: (attributes or {"id": "source"}).get(name)
    element.is_displayed.return_value = True
    element.is_enabled.return_value = True
    driver = Mock()
    driver.current_url = URL
    driver.find_elements.return_value = [element]
    return driver, element


def test_unique_visible_enabled_observed_element_verified():
    driver, element = observed()
    result = verify_observed_element(driver, element, preflight_status="PUBLIC_PAGE_AVAILABLE", page_url=URL)
    assert (result.status, result.strategy, result.value) == ("VERIFIED_UNIQUE", "id", "source")
    driver.find_elements.assert_called_once_with("id", "source")


@pytest.mark.parametrize("reason", ["not_unique", "wrong_element", "not_visible", "not_enabled"])
def test_unusable_candidates_are_not_verified(reason):
    driver, element = observed()
    if reason == "not_unique":
        driver.find_elements.return_value = [element, element]
    elif reason == "wrong_element":
        driver.find_elements.return_value = [Mock()]
    elif reason == "not_visible":
        element.is_displayed.return_value = False
    else:
        element.is_enabled.return_value = False
    result = verify_observed_element(driver, element, preflight_status="PUBLIC_PAGE_AVAILABLE", page_url=URL)
    assert result.status == "MISSING_VERIFIED_LOCATOR"
    assert result.attempts[0].outcome == reason.upper()


def test_preflight_and_redirect_block_before_element_inspection():
    driver, element = observed()
    result = verify_observed_element(driver, element, preflight_status="CAPTCHA_OR_BOT_CHALLENGE", page_url=URL)
    assert result.status == "DISCOVERY_BLOCKED"
    driver.current_url = "https://example.com/"
    result = verify_observed_element(driver, element, preflight_status="PUBLIC_PAGE_AVAILABLE", page_url=URL)
    assert result.status == "DISCOVERY_BLOCKED"
    element.get_dom_attribute.assert_not_called()
    driver.find_elements.assert_not_called()


def test_stale_element_is_explicitly_blocked():
    driver, element = observed()
    element.get_dom_attribute.side_effect = StaleElementReferenceException()
    result = verify_observed_element(driver, element, preflight_status="PUBLIC_PAGE_AVAILABLE", page_url=URL)
    assert (result.status, result.reason) == ("DISCOVERY_BLOCKED", "STALE_ELEMENT")


def test_unstable_attributes_are_not_fabricated():
    driver, element = observed({"class": "random", "id": "ab123456789012"})
    result = verify_observed_element(driver, element, preflight_status="PUBLIC_PAGE_AVAILABLE", page_url=URL)
    assert result.status == "MISSING_VERIFIED_LOCATOR"
    assert not result.attempts
    driver.find_elements.assert_not_called()
