import asyncio

from fastmcp import Client

from agent_platform.mcp_servers import jira_readonly
from agent_platform.services.jira_client import JiraClientError


def test_tool_exposes_only_issue_read_and_never_substitutes_fixtures(monkeypatch):
    seen = []

    def denied(self, key):
        seen.append(key)
        raise JiraClientError("Permission denied")

    monkeypatch.setattr(jira_readonly.JiraIssueClient, "fetch_issue", denied)
    projects = [{"key": "KEY", "name": "IRCTC Air", "project_type": "software"}]
    monkeypatch.setattr(jira_readonly.JiraIssueClient, "list_projects", lambda self: projects)

    async def verify():
        async with Client(jira_readonly.create_server("unit-test-only")) as client:
            assert [tool.name for tool in await client.list_tools()] == [
                "get_issue", "list_projects",
            ]
            assert (await client.call_tool("list_projects", {})).content[0].text
            result = await client.call_tool(
                "get_issue", {"issue_key": "KEY-123"}, raise_on_error=False
            )
            assert result.is_error
            assert seen == ["KEY-123"]

    asyncio.run(verify())
