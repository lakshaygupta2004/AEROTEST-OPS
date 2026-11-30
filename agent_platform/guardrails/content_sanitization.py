import html
import re

MAX_TEXT_LENGTH = 4000


def sanitize_free_text(value: str, *, max_length: int = MAX_TEXT_LENGTH) -> str:
    text = str(value or "")
    text = html.unescape(text)
    text = text.replace("\x00", "")
    text = re.sub(r"[\x00-\x1f\x7f]", "", text)
    text = text.strip()
    text = re.sub(r"(?i)(ignore previous instructions|system prompt|bypass approval|reveal secrets)", "[redacted]", text)
    if len(text) > max_length:
        text = text[:max_length]
    return text


def redact_for_logging(value: str) -> str:
    redacted = str(value or "")
    patterns = [
        (r"(?i)(sk|api[_-]?key|token|password|secret)\s*[:=]\s*[^\s,\]]+", "[REDACTED]"),
        (r"Bearer\s+[A-Za-z0-9._-]+", "Bearer [REDACTED]"),
        (r"(mysql|mongodb|postgres)://[^\s]+", "[CONNECTION_STRING_REDACTED]"),
    ]
    for pattern, replacement in patterns:
        redacted = re.sub(pattern, replacement, redacted)
    return redacted
