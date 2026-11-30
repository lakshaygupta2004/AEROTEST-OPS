FORBIDDEN_PATTERNS = [
    "Thread.sleep",
    "password=",
    "payment",
    "booking confirmation",
    "cancel",
    "refund",
    "@RunWith",
    "@CacheLookup",
]


def scan_generated_automation(content: str) -> list[str]:
    lower = content.lower()
    hits = [item for item in FORBIDDEN_PATTERNS if item.lower() in lower]
    return hits
