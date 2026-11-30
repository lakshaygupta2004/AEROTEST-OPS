"""Verify observed Selenium elements without navigating or authorizing automation."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from selenium.common.exceptions import StaleElementReferenceException
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.remote.webelement import WebElement

from agent_platform.guardrails.locator_discovery import (
    AccessStatus,
    is_approved_url,
    rank_observed_candidates,
)


@dataclass(frozen=True)
class LocatorAttempt:
    strategy: str
    value: str
    match_count: int
    outcome: str


@dataclass(frozen=True)
class LocatorVerification:
    status: Literal["VERIFIED_UNIQUE", "MISSING_VERIFIED_LOCATOR", "DISCOVERY_BLOCKED"]
    attempts: tuple[LocatorAttempt, ...]
    strategy: str = ""
    value: str = ""
    reason: str = ""


def verify_observed_element(
    driver: WebDriver,
    element: WebElement,
    *,
    preflight_status: AccessStatus,
    page_url: str,
) -> LocatorVerification:
    """Verify one observed element on an already-open approved public page.

    The caller must independently classify the current page and identify the
    semantic element. This operation does not navigate, recreate the state,
    capture evidence, or establish that a test case is safe to generate.
    """
    if preflight_status != "PUBLIC_PAGE_AVAILABLE":
        return LocatorVerification("DISCOVERY_BLOCKED", (), reason=preflight_status)
    if not is_approved_url(page_url) or driver.current_url != page_url:
        return LocatorVerification("DISCOVERY_BLOCKED", (), reason="PAGE_STATE_OR_URL_MISMATCH")
    attempts: list[LocatorAttempt] = []
    try:
        attributes = {
            name: element.get_dom_attribute(name) or ""
            for name in ("id", "name", "data-testid", "data-test", "data-qa")
        }
        for candidate in rank_observed_candidates(attributes):
            if driver.current_url != page_url:
                return LocatorVerification("DISCOVERY_BLOCKED", tuple(attempts), reason="PAGE_STATE_OR_URL_MISMATCH")
            strategy = {
                "id": "id",
                "name": "name",
                "css": "css selector",
            }[candidate.strategy]
            matches = driver.find_elements(strategy, candidate.value)
            outcome = "NOT_UNIQUE"
            if len(matches) == 1:
                match = matches[0]
                if match != element:
                    outcome = "WRONG_ELEMENT"
                elif not match.is_displayed():
                    outcome = "NOT_VISIBLE"
                elif not match.is_enabled():
                    outcome = "NOT_ENABLED"
                else:
                    outcome = "VERIFIED_UNIQUE"
            attempts.append(LocatorAttempt(candidate.strategy, candidate.value, len(matches), outcome))
            if driver.current_url != page_url:
                return LocatorVerification("DISCOVERY_BLOCKED", tuple(attempts), reason="PAGE_STATE_OR_URL_MISMATCH")
            if outcome == "VERIFIED_UNIQUE":
                return LocatorVerification(
                    "VERIFIED_UNIQUE", tuple(attempts), candidate.strategy, candidate.value
                )
    except StaleElementReferenceException:
        return LocatorVerification("DISCOVERY_BLOCKED", tuple(attempts), reason="STALE_ELEMENT")
    return LocatorVerification("MISSING_VERIFIED_LOCATOR", tuple(attempts), reason="NO_VERIFIED_CANDIDATE")
