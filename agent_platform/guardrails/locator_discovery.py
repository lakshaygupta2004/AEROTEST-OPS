"""Conservative policy helpers for future isolated Selenium discovery.

These helpers do not open a browser, validate a locator, or authorize a package.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit


AccessStatus = Literal[
    "PUBLIC_PAGE_AVAILABLE",
    "MAINTENANCE_PAGE",
    "ACCESS_DENIED",
    "AUTHENTICATION_CHALLENGE",
    "CAPTCHA_OR_BOT_CHALLENGE",
    "UNEXPECTED_REDIRECT",
    "NETWORK_ERROR",
    "UI_NOT_READY",
]

_STABLE_ATTRIBUTE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,79}$")
_GENERATED_TOKEN = re.compile(
    r"(?:[a-f0-9]{12,}|[0-9]{6,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class LocatorCandidate:
    strategy: Literal["id", "name", "css"]
    value: str
    attribute: str


def is_approved_url(url: str) -> bool:
    """Only the specifically approved public host is allowed."""
    try:
        parsed = urlsplit(url)
        return (
            parsed.scheme.lower() == "https"
            and parsed.hostname is not None
            and parsed.hostname.lower() == "www.air.irctc.co.in"
            and parsed.username is None
            and parsed.password is None
            and parsed.port in (None, 443)
        )
    except ValueError:
        return False


def classify_preflight(
    *,
    current_url: str,
    title: str,
    page_text: str,
    usable_public_ui: bool,
    network_error: bool = False,
) -> AccessStatus:
    """Classify observations; a usable UI must be independently verified by the caller."""
    if network_error:
        return "NETWORK_ERROR"
    if not is_approved_url(current_url):
        return "UNEXPECTED_REDIRECT"
    text = f"{title}\n{page_text}".casefold()
    if re.search(r"\b(captcha|recaptcha|verify (?:that )?you are human|bot challenge)\b", text):
        return "CAPTCHA_OR_BOT_CHALLENGE"
    if re.search(r"\b(access denied|forbidden|403 forbidden)\b", text):
        return "ACCESS_DENIED"
    if re.search(r"\b(maintenance|temporarily unavailable|service unavailable)\b", text):
        return "MAINTENANCE_PAGE"
    if re.search(r"\b(authentication required|sign in to continue|login to continue)\b", text):
        return "AUTHENTICATION_CHALLENGE"
    return "PUBLIC_PAGE_AVAILABLE" if usable_public_ui else "UI_NOT_READY"


def rank_observed_candidates(attributes: dict[str, str]) -> list[LocatorCandidate]:
    """Rank safe selectors from observed attributes; the result is not verification evidence."""
    candidates: list[LocatorCandidate] = []
    for attribute in ("id", "name", "data-testid", "data-test", "data-qa"):
        value = attributes.get(attribute, "")
        if not isinstance(value, str) or not _STABLE_ATTRIBUTE.fullmatch(value):
            continue
        if _GENERATED_TOKEN.search(value):
            continue
        if attribute == "id":
            candidates.append(LocatorCandidate("id", value, attribute))
        elif attribute == "name":
            candidates.append(LocatorCandidate("name", value, attribute))
        else:
            candidates.append(LocatorCandidate("css", f'[{attribute}="{value}"]', attribute))
    return candidates
