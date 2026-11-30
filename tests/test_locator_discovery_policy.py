import pytest

from agent_platform.guardrails.locator_discovery import (
    classify_preflight,
    is_approved_url,
    rank_observed_candidates,
)


@pytest.mark.parametrize(
    ("url", "approved"),
    [
        ("https://www.air.irctc.co.in/", True),
        ("https://www.air.irctc.co.in:443/search", True),
        ("http://www.air.irctc.co.in/", False),
        ("https://www.air.irctc.co.in.attacker.example/", False),
        ("https://www.air.irctc.co.in@attacker.example/", False),
        ("https://user@www.air.irctc.co.in/", False),
        ("https://www.air.irctc.co.in:444/", False),
        ("https://www.air.irctc.co.in:bad/", False),
    ],
)
def test_url_allowlist(url, approved):
    assert is_approved_url(url) is approved


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Please solve the CAPTCHA", "CAPTCHA_OR_BOT_CHALLENGE"),
        ("Access denied", "ACCESS_DENIED"),
        ("Site under maintenance", "MAINTENANCE_PAGE"),
        ("Sign in to continue", "AUTHENTICATION_CHALLENGE"),
    ],
)
def test_access_barriers_override_public_ui(text, expected):
    assert classify_preflight(
        current_url="https://www.air.irctc.co.in/",
        title="", page_text=text, usable_public_ui=True,
    ) == expected


def test_redirect_and_readiness_fail_closed():
    kwargs = {"title": "", "page_text": "", "usable_public_ui": False}
    assert classify_preflight(current_url="https://example.com/", **kwargs) == "UNEXPECTED_REDIRECT"
    assert classify_preflight(current_url="https://www.air.irctc.co.in/", **kwargs) == "UI_NOT_READY"
    assert classify_preflight(current_url="", network_error=True, **kwargs) == "NETWORK_ERROR"
    assert classify_preflight(
        current_url="https://www.air.irctc.co.in/",
        title="", page_text="Login", usable_public_ui=True,
    ) == "PUBLIC_PAGE_AVAILABLE"


def test_ranking_only_uses_conservative_observed_attributes():
    candidates = rank_observed_candidates({
        "id": "source-airport",
        "name": "sourceCity",
        "data-testid": "airport-search",
        "data-test": 'quote"]',
        "data-qa": "123456789012",
        "class": "dynamic-class",
    })
    assert [(item.strategy, item.value) for item in candidates] == [
        ("id", "source-airport"),
        ("name", "sourceCity"),
        ("css", '[data-testid="airport-search"]'),
    ]
