"""Authenticated Jira intake over loopback Streamable HTTP."""

import os
from typing import Any

from fastmcp import FastMCP
from fastmcp.server.auth.providers.jwt import StaticTokenVerifier

from agent_platform.services.jira_client import JiraIssueClient


def get_issue(issue_key: str) -> dict[str, Any]:
    """Fetch one live Jira issue by key using the project's local credentials."""
    return JiraIssueClient().fetch_issue(issue_key)


def list_projects() -> list[dict[str, str]]:
    """List Jira projects visible to the configured read-only account."""
    return JiraIssueClient().list_projects()


def create_server(token: str) -> FastMCP:
    if not token.strip():
        raise ValueError("Set JIRA_MCP_BEARER_TOKEN before starting the local server.")
    auth = StaticTokenVerifier(tokens={token: {"client_id": "local-jira", "scopes": ["jira:read"]}},
                               required_scopes=["jira:read"])
    return FastMCP("AEROTEST read-only Jira", auth=auth, tools=[get_issue, list_projects])


if __name__ == "__main__":
    create_server(os.getenv("JIRA_MCP_BEARER_TOKEN", "")).run(
        transport="streamable-http", host="127.0.0.1", port=8000, path="/mcp"
    )
