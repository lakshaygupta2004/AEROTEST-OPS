import json

from ui import app as dashboard
from run_local_demo import run_replay


def csrf_post(client, *args, **kwargs):
    client.get("/runs/new")
    with client.session_transaction() as session:
        token = session["csrf_token"]
    kwargs.setdefault("headers", {})["X-CSRF-Token"] = token
    return client.post(*args, **kwargs)


def test_mission_control_loads_replacement_run_filter_asset():
    client = dashboard.app.test_client()

    page = client.get("/")
    script = client.get("/static/mission_control.js")

    assert page.status_code == 200
    assert b"mission_control.js" in page.data
    assert script.status_code == 200
    assert b"run-filter" in script.data


def test_new_run_form_wires_agents_and_detail_pages(tmp_path, monkeypatch):
    fixed_run_id = "RUN-20261117-111500"

    def create_test_run(story_id, **kwargs):
        return run_replay(story_id, fixed_run_id, tmp_path, **kwargs)

    monkeypatch.setattr(dashboard, "run_replay", create_test_run)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    page = client.get("/runs/new")
    assert b'<option value="jira" selected>' in page.data
    assert b'name="use_openai" checked' in page.data
    assert b"form_progress.js" in page.data
    progress_script = client.get("/static/form_progress.js")
    assert progress_script.status_code == 200
    assert b"Preparing downstream agents" in progress_script.data
    response = csrf_post(client,
        "/runs/new",
        data={
            "story_id": "KEY-123",
            "summary": "Flight search supports route selection",
            "acceptance_criteria": "Results show the selected airports",
            "business_rules": "Source and destination cannot be the same",
            "test_data_json": json.dumps(
                {
                    "KEY-123-AC-001": {
                        "source": "BOM",
                        "destination": "DEL",
                        "steps": [
                            {
                                "action": "Search the supplied route",
                                "expected_observation": "The results show BOM and DEL",
                            }
                        ],
                    }
                }
            ),
        },
        follow_redirects=True,
    )

    assert page.status_code == 200
    assert response.status_code == 200
    assert b"Agent hand-offs" in response.data
    assert b"KEY-123" in response.data
    assert client.get(f"/run/{fixed_run_id}/requirements").status_code == 200
    scenario_page = client.get(f"/run/{fixed_run_id}/scenarios")
    assert scenario_page.status_code == 200
    assert b"Functional" in scenario_page.data
    assert b"Requirement" in scenario_page.data
    assert b"aria-pressed=\"true\"" in scenario_page.data
    filters_script = client.get("/static/scenario_filters.js")
    assert filters_script.status_code == 200
    assert b"selectedKind !== \"all\"" in filters_script.data
    test_case_page = client.get(f"/run/{fixed_run_id}/test-cases")
    assert test_case_page.status_code == 200
    assert b"1. Search the supplied route" in test_case_page.data
    assert b"Expected: The results show BOM and DEL" in test_case_page.data
    requirement_page = client.get(f"/run/{fixed_run_id}/requirements")
    assert b"Requirement Analysis" in requirement_page.data
    assert b"Scenarios" in requirement_page.data
    assert b"TraceQA assistant" in requirement_page.data
    assert client.get(f"/api/runs/{fixed_run_id}/status").get_json()["test_cases"] == 3
    assert client.get("/api/health").get_json()["live_irctc_enabled"] is True


def test_new_run_page_loads_before_jira_project_lookup(monkeypatch):
    class JiraClientThatMustNotBlockPageRender:
        def list_projects(self):
            raise AssertionError("Project lookup should happen asynchronously after page render.")

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", JiraClientThatMustNotBlockPageRender)
    client = dashboard.app.test_client()

    response = client.get("/runs/new")

    assert response.status_code == 200
    assert b"Loading projects from Jira" in response.data
    assert b"jira_projects.js" in response.data


def test_jira_project_endpoint_returns_projects_or_explicit_error(monkeypatch):
    class JiraClientWithProjects:
        def list_projects(self):
            return [{"key": "KEY", "name": "IRCTC Air"}]

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", JiraClientWithProjects)
    client = dashboard.app.test_client()

    response = client.get("/api/jira/projects")

    assert response.status_code == 200
    assert response.get_json() == {"projects": [{"key": "KEY", "name": "IRCTC Air"}]}


def test_new_run_fails_fast_with_clear_message_when_local_proxy_is_unavailable(monkeypatch):
    class FakeJiraClient:
        def list_projects(self):
            return []

    def reject_model_request():
        raise dashboard.ModelEndpointUnavailableError(
            "The local AI proxy is unavailable. Start the proxy, then retry."
        )

    def reject_run(*_args, **_kwargs):
        raise AssertionError("A run must not start when the configured proxy is unavailable.")

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", FakeJiraClient)
    monkeypatch.setattr(dashboard, "require_model_endpoint_available", reject_model_request)
    monkeypatch.setattr(dashboard, "run_replay", reject_run)
    client = dashboard.app.test_client()

    response = csrf_post(
        client,
        "/runs/new",
        data={
            "story_id": "KEY-123",
            "summary": "Flight search",
            "source_mode": "manual",
            "action": "run",
            "use_openai": "on",
        },
    )

    assert response.status_code == 503
    assert b"The local AI proxy is unavailable" in response.data


def test_ui_rejects_bad_inputs_and_only_downloads_run_artifacts(tmp_path, monkeypatch):
    result = run_replay("KEY-123", "RUN-20261117-111501", tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    invalid_run = csrf_post(client,
        "/runs/new",
        data={"story_id": "../../outside", "summary": "Bad", "test_data_json": "{}"},
    )
    existing_download = client.get(
        f"/run/{result['run_id']}/artifact/requirements"
    )
    missing_download = client.get(
        f"/run/{result['run_id']}/artifact/not-a-real-artifact"
    )
    assert invalid_run.status_code == 400
    assert existing_download.status_code == 200
    assert missing_download.status_code == 404
    assert client.get("/run/RUN-20261117-111599/requirements").status_code == 404


def test_issue_search_opens_saved_run_or_prefilled_jira_form(tmp_path, monkeypatch):
    result = run_replay("KEY-123", "RUN-20261117-111502", tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    found = client.get("/issues/search?issue_key=key-123")
    missing = client.get("/issues/search?issue_key=KEY-999", follow_redirects=True)

    assert found.status_code == 200
    assert b"SAVED ANALYSES" in found.data
    assert result["run_id"].encode() in found.data
    assert missing.status_code == 200
    assert b'value="KEY-999"' in missing.data


def test_issue_search_rejects_invalid_issue_key(tmp_path, monkeypatch):
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    response = dashboard.app.test_client().get("/issues/search?issue_key=..%2Foutside")

    assert response.status_code == 400
    assert b"valid Jira issue key" in response.data


def test_new_run_fetches_jira_read_only_then_generates_from_refetched_issue(
    tmp_path,
    monkeypatch,
):
    fixed_run_id = "RUN-20261117-115600"
    source_issue = {
        "key": "KEY-123",
        "summary": "Flight search source",
        "description": "As a user, I want to search flights.",
        "raw_description": "As a user, I want to search flights.\nResults show the selected route.",
        "status": "In Progress",
        "issue_type": "Story",
        "url": "https://jira.example.test/browse/KEY-123",
        "acceptance_criteria": ["Results show the selected route."],
        "business_rules": [],
        "dependencies": [],
        "additional_requirement_fields": {},
    }

    class FakeJiraClient:
        def list_projects(self):
            return [{"key": "KEY", "name": "IRCTC Air"}]

        def fetch_issue(self, issue_key):
            assert issue_key == "KEY-123"
            return source_issue

    import run_local_demo

    def create_test_run(issue_key, **kwargs):
        return run_local_demo.run_jira_analysis(
            issue_key,
            fixed_run_id,
            tmp_path,
            **kwargs,
        )

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", FakeJiraClient)
    monkeypatch.setattr(run_local_demo, "JiraMCPIssueClient", FakeJiraClient)
    monkeypatch.setattr(dashboard, "run_jira_analysis", create_test_run)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    fetched = csrf_post(client,
        "/runs/new",
        data={"project_key": "KEY", "story_id": "KEY-123", "action": "fetch_jira"},
    )
    assert fetched.status_code == 200
    assert b"Flight search source" in fetched.data
    assert b"https://jira.example.test/browse/KEY-123" in fetched.data
    assert b'<option value="jira" selected>' in fetched.data

    generated = csrf_post(client,
        "/runs/new",
        data={
            "story_id": "KEY-123",
            "project_key": "KEY",
            "source_mode": "jira",
            "action": "run",
            "test_data_json": "{}",
        },
        follow_redirects=True,
    )
    assert generated.status_code == 200
    assert b"Deterministic local" in generated.data
    run_data = json.loads(
        (tmp_path / "runs" / fixed_run_id / "run.json").read_text(encoding="utf-8")
    )
    assert run_data["source_issue"]["url"] == source_issue["url"]
    assert run_data["requirement_summary"] == source_issue["summary"]


def test_new_run_generates_directly_from_any_entered_jira_key(tmp_path, monkeypatch):
    source_issue = {
        "key": "KEY-42",
        "summary": "Flight results support sorting",
        "description": "As a traveller, I want to sort flight results.",
        "status": "To Do",
        "issue_type": "Story",
        "url": "https://jira.example.test/browse/KEY-42",
        "acceptance_criteria": ["Results can be sorted by fare."],
        "business_rules": [],
        "dependencies": [],
    }

    class FakeJiraClient:
        def list_projects(self):
            return [{"key": "KEY", "name": "IRCTC Air"}]

        def fetch_issue(self, issue_key):
            assert issue_key == "KEY-42"
            return source_issue

    import run_local_demo

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", FakeJiraClient)
    monkeypatch.setattr(run_local_demo, "JiraMCPIssueClient", FakeJiraClient)
    monkeypatch.setattr(
        dashboard,
        "run_jira_analysis",
        lambda issue_key, **kwargs: run_local_demo.run_jira_analysis(
            issue_key, "RUN-20261117-120001", tmp_path, **kwargs
        ),
    )
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    generated = csrf_post(client,
        "/runs/new",
        data={"project_key": "KEY", "story_id": "KEY-42", "source_mode": "jira", "action": "run"},
        follow_redirects=True,
    )

    assert generated.status_code == 200
    assert b"KEY-42" in generated.data
    assert (tmp_path / "runs" / "RUN-20261117-120001" / "run.json").is_file()


def test_new_run_rejects_issue_key_outside_selected_project(monkeypatch):
    class FakeJiraClient:
        def list_projects(self):
            return [{"key": "KEY", "name": "IRCTC Air"}]

    monkeypatch.setattr(dashboard, "JiraMCPIssueClient", FakeJiraClient)
    client = dashboard.app.test_client()
    response = csrf_post(
        client,
        "/runs/new",
        data={
            "project_key": "KEY",
            "story_id": "OTHER-42",
            "source_mode": "jira",
            "action": "run",
        },
    )
    assert response.status_code == 400
    assert b"must belong to the selected project" in response.data


def test_run_chat_answers_from_selected_agent_in_plain_text(tmp_path, monkeypatch):
    result = run_replay("KEY-123", "RUN-20261117-120002", tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    captured = {}

    def answer(system_prompt, source_payload):
        captured["system_prompt"] = system_prompt
        captured["source_payload"] = source_payload
        return "Agent 1 found three requirements and one clarification."

    monkeypatch.setattr(dashboard, "invoke_plain_text", answer)
    client = dashboard.app.test_client()

    detail = client.get(f"/run/{result['run_id']}")
    response = csrf_post(client,
        f"/api/runs/{result['run_id']}/chat",
        json={
            "agent": "requirements",
            "question": "What did Agent 1 find?",
            "history": [],
        },
    )

    assert detail.status_code == 200
    assert b"TraceQA assistant" in detail.data
    assert response.status_code == 200
    assert response.get_json()["answer"] == "Agent 1 found three requirements and one clarification."
    assert list(captured["source_payload"]["selected_agent_outputs"]) == [
        "Agent 1 \u2014 Requirements"
    ]
    assert "plain text only" in captured["system_prompt"]

    all_agents = csrf_post(client,
        f"/api/runs/{result['run_id']}/chat",
        json={"agent": "all", "question": "Summarize this run.", "history": []},
    )
    assert all_agents.status_code == 200
    assert set(captured["source_payload"]["selected_agent_outputs"]) == {
        label for label, _ in dashboard.CHAT_AGENT_FIELDS.values()
    }


def test_run_chat_rejects_invalid_scope_and_untrusted_markup_response(tmp_path, monkeypatch):
    result = run_replay("KEY-123", "RUN-20261117-120003", tmp_path)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    client = dashboard.app.test_client()

    invalid_scope = csrf_post(client,
        f"/api/runs/{result['run_id']}/chat",
        json={"agent": [], "question": "Tell me about the run."},
    )

    def reject_markup(*_):
        raise ValueError("The chat model returned markup instead of plain English. Please retry.")

    monkeypatch.setattr(dashboard, "invoke_plain_text", reject_markup)
    markup_response = csrf_post(client,
        f"/api/runs/{result['run_id']}/chat",
        json={"agent": "all", "question": "Tell me about the run."},
    )

    assert invalid_scope.status_code == 400
    assert markup_response.status_code == 503
    assert "plain English" in markup_response.get_json()["error"]
