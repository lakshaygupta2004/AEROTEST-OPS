import httpx
import pytest

from agent_platform.services.jira_client import JiraClientError, JiraIssueClient


def client(handler):
    return JiraIssueClient(base_url="https://jira.example.test", email="reviewer@example.test",
                           api_token="test-token", transport=httpx.MockTransport(handler))


def test_status_lookup_uses_only_minimal_read_request():
    calls = []

    def handler(request):
        calls.append(request)
        assert request.method == "GET"
        assert request.url.path == "/rest/api/3/issue/KEY-12"
        assert request.url.params["fields"] == "status,resolution,updated"
        return httpx.Response(200, json={"key": "KEY-12", "fields": {
            "status": {"name": "Done", "statusCategory": {"key": "done"}},
            "resolution": {"name": "Done"}, "updated": "2026-11-26T09:38:35+05:30",
        }})

    result = client(handler).fetch_issue_status("key-12")
    assert result["status"] == "Done" and result["resolution"] == "Done"
    assert len(calls) == 1


@pytest.mark.parametrize("code", [401, 403, 404, 500, 302])
def test_status_lookup_surfaces_http_errors(code):
    with pytest.raises(JiraClientError):
        client(lambda request: httpx.Response(code, json={})).fetch_issue_status("KEY-12")


@pytest.mark.parametrize("payload", [{}, [], {"key": "KEY-99"}, {"key": "KEY-12", "fields": {}},
                                     {"key": "KEY-12", "fields": {"status": {"name": ""}}}])
def test_status_lookup_rejects_malformed_response(payload):
    with pytest.raises(JiraClientError):
        client(lambda request: httpx.Response(200, json=payload)).fetch_issue_status("KEY-12")


def test_status_lookup_timeout_is_retryable_error():
    def handler(request):
        raise httpx.ReadTimeout("timeout", request=request)

    with pytest.raises(JiraClientError, match="timed out"):
        client(handler).fetch_issue_status("KEY-12")
