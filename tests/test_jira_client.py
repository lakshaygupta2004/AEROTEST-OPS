import json

import httpx
import pytest

from agent_platform.services.jira_client import JiraClientError, JiraIssueClient


def _adf_paragraph(text: str) -> dict:
    return {
        "type": "paragraph",
        "content": [{"type": "text", "text": text}],
    }


def test_list_projects_uses_read_only_pagination_and_returns_project_choices():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.params["startAt"], request.url.params["maxResults"]))
        if request.url.params["startAt"] == "0":
            return httpx.Response(200, json={
                "values": [{"key": "KEY", "name": "IRCTC Air", "projectTypeKey": "software"}],
                "isLast": False,
            })
        return httpx.Response(200, json={"values": [], "isLast": True})

    projects = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).list_projects()

    assert projects == [{"key": "KEY", "name": "IRCTC Air", "project_type": "software"}]
    assert calls == [("0", "100"), ("1", "100")]


def test_fetch_issue_parses_story_and_description_criteria():
    paragraphs = [
        "Requirement ID: REQ001",
        "User Story ID: US001",
        "As a flight-search user,",
        "I want to select a one-way flight,",
        "so that I can verify the pre-booking flow.",
        "The user can select One Way.",
        "A return date is not mandatory.",
        "11. Book Now opens the login popup.",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/issue/KEY-1":
            assert request.headers["authorization"].startswith("Basic ")
            return httpx.Response(
                200,
                json={
                    "key": "KEY-1",
                    "fields": {
                        "summary": "One-way flight search",
                        "description": {
                            "type": "doc",
                            "content": [_adf_paragraph(text) for text in paragraphs],
                        },
                        "status": {"name": "In Progress"},
                        "issuetype": {"name": "Story"},
                    },
                },
            )
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    issue = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).fetch_issue("key-1")

    assert issue["key"] == "KEY-1"
    assert issue["summary"] == "One-way flight search"
    assert "As a flight-search user" in issue["description"]
    assert "The user can select One Way." not in issue["description"]
    assert issue["acceptance_criteria"] == [
        "The user can select One Way.",
        "A return date is not mandatory.",
        "Book Now opens the login popup.",
    ]
    assert issue["status"] == "In Progress"
    assert issue["url"] == "https://jira.example.test/browse/KEY-1"


def test_fetch_issue_separates_acceptance_criteria_and_rules_from_description():
    description = [
        "SUMMARY",
        "One-way flight search",
        "USER STORY",
        "As a traveller,",
        "I want to search one-way flights,",
        "so that I can see available flights.",
        "BUSINESS OBJECTIVE",
        "Validate a public flight-search journey.",
        "DESCRIPTION",
        "The search uses airport-code matching.",
        "ACCEPTANCE CRITERIA",
        "AC1. The source matches the requested airport code.",
        "AC2. The results show an observable terminal state.",
        "BR1. Source and destination must be different.",
        "BR2. Live flight and fare values are dynamic.",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/issue/KEY-4":
            return httpx.Response(
                200,
                json={
                    "key": "KEY-4",
                    "fields": {
                        "summary": "One-way flight search",
                        "description": {
                            "type": "doc",
                            "content": [_adf_paragraph(text) for text in description],
                        },
                    },
                },
            )
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    issue = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).fetch_issue("KEY-4")

    assert issue["acceptance_criteria"] == [
        "The source matches the requested airport code.",
        "The results show an observable terminal state.",
    ]
    assert issue["business_rules"] == [
        "Source and destination must be different.",
        "Live flight and fare values are dynamic.",
    ]
    assert "BUSINESS OBJECTIVE" in issue["description"]
    assert "DESCRIPTION" in issue["description"]
    assert "AC1." not in issue["description"]
    assert "BR1." not in issue["description"]
    assert issue["raw_description"].endswith("BR2. Live flight and fare values are dynamic.")


def test_fetch_issue_extracts_numbered_business_rules_without_heading():
    description = [
        "As a traveller,",
        "I want to search for flights,",
        "so that I can view current options.",
        "BR1. Source and destination must be different.",
        "BR2. Fare values are dynamic.",
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/issue/KEY-5":
            return httpx.Response(
                200,
                json={
                    "key": "KEY-5",
                    "fields": {
                        "summary": "Flight search",
                        "description": {
                            "type": "doc",
                            "content": [_adf_paragraph(text) for text in description],
                        },
                    },
                },
            )
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    issue = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).fetch_issue("KEY-5")

    assert issue["business_rules"] == [
        "Source and destination must be different.",
        "Fare values are dynamic.",
    ]
    assert issue["acceptance_criteria"] == []


def test_fetch_issue_uses_named_custom_requirement_fields():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rest/api/3/issue/KEY-2":
            return httpx.Response(
                200,
                json={
                    "key": "KEY-2",
                    "fields": {
                        "summary": "A story",
                        "description": None,
                        "customfield_10001": "Results show the selected route",
                        "customfield_10002": "The return date must follow departure",
                    },
                },
            )
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(
                200,
                json=[
                    {"id": "customfield_10001", "name": "Acceptance Criteria"},
                    {"id": "customfield_10002", "name": "Business Rules"},
                ],
            )
        return httpx.Response(404)

    issue = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).fetch_issue("KEY-2")

    assert issue["acceptance_criteria"] == ["Results show the selected route"]
    assert issue["business_rules"] == ["The return date must follow departure"]
    assert issue["additional_requirement_fields"] == {
        "Acceptance Criteria": "Results show the selected route",
        "Business Rules": "The return date must follow departure",
    }


def test_fetch_issue_reports_auth_failures_without_response_body():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        return httpx.Response(401, text="sensitive auth response")

    client = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(JiraClientError, match="authentication or permission denied"):
        client.fetch_issue("KEY-3")


def test_fetch_issue_requires_https_and_credentials():
    with pytest.raises(JiraClientError, match="HTTPS"):
        JiraIssueClient(
            base_url="http://jira.example.test",
            email="user@example.test",
            api_token="test-token",
        ).fetch_issue("KEY-3")

    with pytest.raises(JiraClientError, match="credentials are not configured"):
        JiraIssueClient(
            base_url="https://jira.example.test",
            email="",
            api_token="",
        ).fetch_issue("KEY-3")


def test_create_issue_accepts_project_key_and_returns_created_issue():
    created_payload = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/rest/api/3/issue":
            created_payload.update(json.loads(request.content))
            return httpx.Response(201, json={"key": "KAN-42"})
        if request.method == "GET" and request.url.path == "/rest/api/3/issue/KAN-42":
            return httpx.Response(200, json={
                "key": "KAN-42",
                "fields": {
                    "summary": "AEROTEST OPS Jira-write integration test",
                    "description": {"type": "doc", "content": [_adf_paragraph("Test issue.")]},
                    "status": {"name": "To Do"},
                    "issuetype": {"name": "Story"},
                },
            })
        if request.method == "GET" and request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    issue = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).create_issue(
        "kan",
        "AEROTEST OPS Jira-write integration test",
        "Test issue.",
        issue_type="Story",
        acceptance_criteria=["Jira returns a generated issue key."],
    )

    assert created_payload["fields"]["project"]["key"] == "KAN"
    assert created_payload["fields"]["summary"] == "AEROTEST OPS Jira-write integration test"
    acceptance = created_payload["fields"]["description"]["content"][1]
    assert acceptance["type"] == "bulletList"
    assert acceptance["content"][0]["content"][0]["content"][0]["text"] == (
        "Jira returns a generated issue key."
    )
    assert issue["key"] == "KAN-42"
    assert issue["summary"] == "AEROTEST OPS Jira-write integration test"


def test_create_issue_rejects_issue_key_where_project_key_is_required():
    client = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )

    with pytest.raises(ValueError, match="Invalid project key"):
        client.create_issue("KAN-42", "Test issue", "Test description")


def test_defect_creation_discovers_default_type_and_uses_idempotency_label():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/rest/api/3/issue/createmeta/KEY/issuetypes":
            return httpx.Response(200, json={
                "issueTypes": [{"id": "1", "name": "Bug", "isDefault": True}],
            })
        if request.url.path == "/rest/api/3/search/jql":
            return httpx.Response(200, json={"issues": []})
        if request.url.path == "/rest/api/3/issue":
            body = json.loads(request.content)
            assert body["fields"]["issuetype"] == {"name": "Bug"}
            assert body["fields"]["labels"] == ["aerotest-defect-DEF-ABC123"]
            return httpx.Response(201, json={"key": "KEY-44"})
        if request.url.path == "/rest/api/3/issue/KEY-44":
            return httpx.Response(200, json={
                "key": "KEY-44",
                "fields": {
                    "summary": "Public search failure",
                    "description": {"type": "doc", "content": [_adf_paragraph("Evidence")]},
                    "status": {"name": "Open"},
                    "issuetype": {"name": "Bug"},
                },
            })
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    issue = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).create_issue(
        "KEY",
        "Public search failure",
        "Internal Defect ID: DEF-ABC123",
        issue_type=None,
        idempotency_label="aerotest-defect-DEF-ABC123",
    )

    assert issue["key"] == "KEY-44"
    assert calls[0] == ("GET", "/rest/api/3/search/jql")
    assert ("GET", "/rest/api/3/issue/createmeta/KEY/issuetypes") in calls
    assert ("POST", "/rest/api/3/issue") in calls


def test_defect_creation_retry_reuses_existing_issue_without_posting():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/rest/api/3/search/jql":
            return httpx.Response(200, json={"issues": [{"key": "KEY-44"}]})
        if request.url.path == "/rest/api/3/issue/KEY-44":
            return httpx.Response(200, json={
                "key": "KEY-44",
                "fields": {
                    "summary": "Existing defect",
                    "description": {"type": "doc", "content": [_adf_paragraph("Evidence")]},
                    "status": {"name": "Open"},
                    "issuetype": {"name": "Bug"},
                },
            })
        if request.url.path == "/rest/api/3/field":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    issue = JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).create_issue(
        "KEY",
        "Existing defect",
        "Evidence",
        issue_type=None,
        idempotency_label="aerotest-defect-DEF-ABC123",
    )

    assert issue["key"] == "KEY-44"
    assert not any(method == "POST" for method, _ in calls)


def test_defect_issue_update_uses_mocked_jira_transport():
    updates = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "PUT" and request.url.path == "/rest/api/3/issue/KEY-44":
            updates.append(json.loads(request.content))
            return httpx.Response(204)
        return httpx.Response(404)

    JiraIssueClient(
        base_url="https://jira.example.test",
        email="user@example.test",
        api_token="test-token",
        transport=httpx.MockTransport(handler),
    ).update_issue("KEY-44", "Updated defect", "Updated evidence")

    assert updates[0]["fields"]["summary"] == "Updated defect"
    assert updates[0]["fields"]["description"]["content"][0]["content"][0]["text"] == (
        "Updated evidence"
    )
