from __future__ import annotations

import json
from typing import Any

try:
    from fastmcp import FastMCP
except Exception:  # pragma: no cover
    class FastMCP:  # type: ignore[override]
        def __init__(self, name: str):
            self.name = name

        def tool(self, *args, **kwargs):
            def decorator(func):
                return func
            return decorator


mcp = FastMCP("Jira Requirements MCP")


@mcp.tool()
def get_user_story(story_id: str) -> str:
    return json.dumps({"story_id": story_id, "summary": "Flight search validation story", "status": "Ready"})


@mcp.tool()
def get_acceptance_criteria(story_id: str) -> str:
    return json.dumps({"story_id": story_id, "criteria": ["Results must be shown for valid routes", "Login popup should appear at booking boundary"]})


@mcp.tool()
def get_business_rules(story_id: str) -> str:
    return json.dumps({"story_id": story_id, "rules": ["Source and destination cannot match", "Return date must not precede departure date"]})


@mcp.tool()
def get_issue(issue_key: str) -> str:
    return json.dumps({"key": issue_key, "summary": "IRCTC Air searchable flight requirement", "status": "Open"})


@mcp.tool()
def search_issues(search_text: str = "", max_results: int = 20) -> str:
    return json.dumps({"results": [{"key": "KEY-1", "summary": "One-way flight search and fare selection"}]})


@mcp.tool()
def boundary_values() -> str:
    return json.dumps({"values": [1, 2, 3]})


@mcp.tool()
def equivalence_partitions() -> str:
    return json.dumps({"partitions": ["valid route", "invalid route"]})


@mcp.tool()
def threshold_values() -> str:
    return json.dumps({"thresholds": ["return date must be after departure"]})


if __name__ == "__main__":
    print("Jira Requirements MCP server stub is ready.")
