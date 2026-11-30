import re

SECRET_PATTERNS = [
    (r"(?i)(OPENAI_API_KEY|JIRA_API_TOKEN|MYSQL_PASSWORD|password|api_key|token)\s*[:=]\s*[^\s\n]+", "[SECRET_REDACTED]"),
    (r"Bearer\s+[A-Za-z0-9._-]+", "Bearer [SECRET_REDACTED]"),
    (r"(mysql|postgres|mongodb)://[^\s]+", "[CONNECTION_STRING_REDACTED]"),
]


def redact_secrets(value: str) -> str:
    redacted = str(value or "")
    for pattern, replacement in SECRET_PATTERNS:
        redacted = re.sub(pattern, replacement, redacted)
    return redacted
