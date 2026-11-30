from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def get_env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


PROJECT_ROOT = ROOT
RUNS_ROOT = ROOT / "runs"
OUTPUTS_ROOT = ROOT / "outputs"
EVIDENCE_ROOT = ROOT / "evidence"
JIRA_URL = get_env("JIRA_URL")
JIRA_EMAIL = get_env("JIRA_EMAIL")
JIRA_API_TOKEN = get_env("JIRA_API_TOKEN")
JIRA_PROJECT_KEY = get_env("JIRA_PROJECT_KEY")
JIRA_MCP_URL = get_env("JIRA_MCP_URL", "http://127.0.0.1:8000/mcp")
JIRA_MCP_BEARER_TOKEN = get_env("JIRA_MCP_BEARER_TOKEN")
ARTIFACT_MCP_URL = get_env("ARTIFACT_MCP_URL", "http://127.0.0.1:8001/mcp")
OPENAI_API_KEY = get_env("OPENAI_API_KEY")
OPENAI_BASE_URL = get_env("OPENAI_BASE_URL")
OPENAI_MODEL = get_env("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_VERIFY_SSL = get_env("OPENAI_VERIFY_SSL", "true").lower() not in {"0", "false", "no", "off"}
LOG_LEVEL = get_env("LOG_LEVEL", "DEBUG")
FLASK_HOST = get_env("FLASK_HOST", "127.0.0.1")
FLASK_PORT = int(get_env("FLASK_PORT", "5000"))
MAX_PARALLEL_STORIES = int(get_env("MAX_PARALLEL_STORIES", "3"))
SELENIUM_PARALLEL = get_env("SELENIUM_PARALLEL", "false").lower() == "true"
SELENIUM_THREAD_COUNT = int(get_env("SELENIUM_THREAD_COUNT", "1"))


def get_bool_env(name: str, default: bool = False) -> bool:
    return get_env(name, str(default)).lower() in {"1", "true", "yes", "on", "enabled"}


LIVE_JIRA_ENABLED = get_bool_env("AEROTEST_LIVE_JIRA_ENABLED", True)
JIRA_STATUS_SYNCHRONIZATION_ENABLED = get_bool_env(
    "AEROTEST_JIRA_STATUS_SYNCHRONIZATION_ENABLED", False,
)
LIVE_OPENAI_ENABLED = get_bool_env("AEROTEST_LIVE_OPENAI_ENABLED", True)
LIVE_IRCTC_ENABLED = get_bool_env("AEROTEST_LIVE_IRCTC_ENABLED", True)
LIVE_SEARCH_ENABLED = get_bool_env("AEROTEST_LIVE_SEARCH_ENABLED", True)
LIVE_LOGIN_POPUP_ENABLED = get_bool_env("AEROTEST_LIVE_LOGIN_POPUP_ENABLED", True)
LIVE_BOOKING_ENABLED = get_bool_env("AEROTEST_LIVE_BOOKING_ENABLED", False)
LIVE_PAYMENT_ENABLED = get_bool_env("AEROTEST_LIVE_PAYMENT_ENABLED", False)
LIVE_CANCELLATION_ENABLED = get_bool_env("AEROTEST_LIVE_CANCELLATION_ENABLED", False)
LIVE_REFUND_ENABLED = get_bool_env("AEROTEST_LIVE_REFUND_ENABLED", False)
