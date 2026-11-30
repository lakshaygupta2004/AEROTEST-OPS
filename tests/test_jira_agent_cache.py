from copy import deepcopy
import json
import sqlite3
from pathlib import Path

from agent_platform.agents.requirement_agent import RequirementAgent
from agent_platform.agents.test_case_agent import TestCaseAgent
from agent_platform.agents.test_generation_agent import TestGenerationAgent
import run_local_demo


def _issue():
    return {
        "key": "KEY-123",
        "summary": "Flight search source",
        "description": "As a user, I want to search flights.",
        "raw_description": (
            "As a user, I want to search flights.\n"
            "The results show the selected route."
        ),
        "status": "In Progress",
        "issue_type": "Story",
        "url": "https://jira.example.test/browse/KEY-123",
        "acceptance_criteria": ["The results show the selected route."],
        "business_rules": [],
        "dependencies": [],
        "additional_requirement_fields": {},
    }


def _count_agent_runs(monkeypatch):
    counts = {"Agent 1 - Requirements": 0, "Agent 2 - Scenarios": 0, "Agent 3 - Test Cases": 0}
    for agent_type, label in (
        (RequirementAgent, "Agent 1 - Requirements"),
        (TestGenerationAgent, "Agent 2 - Scenarios"),
        (TestCaseAgent, "Agent 3 - Test Cases"),
    ):
        original = agent_type.run

        def counted(self, *args, _original=original, _label=label, **kwargs):
            counts[_label] += 1
            return _original(self, *args, **kwargs)

        monkeypatch.setattr(agent_type, "run", counted)
    return counts


def _disable_agent4(monkeypatch):
    def skip_pipeline(run_id, output_root, run, **kwargs):
        return {
            "automation": run["automation"],
            "execution": run["execution"],
            "status": run["status"],
            "agent5_handoff": {},
            "agent5_execution_report": {},
            "agent5_artifact_mcp_reference": {},
            "artifacts": {},
        }

    monkeypatch.setattr(run_local_demo, "run_agent4_generalized_replay", skip_pipeline)


def test_identical_jira_input_reuses_validated_agents_1_to_3(tmp_path, monkeypatch):
    issue = _issue()

    class FakeJiraClient:
        def fetch_issue(self, issue_key):
            assert issue_key == "KEY-123"
            return deepcopy(issue)

    monkeypatch.setattr(run_local_demo, "JiraMCPIssueClient", FakeJiraClient)
    _disable_agent4(monkeypatch)
    counts = _count_agent_runs(monkeypatch)
    registry = tmp_path / "cache" / "registry.sqlite3"
    artifacts = tmp_path / "cache" / "artifacts"

    first = run_local_demo.run_jira_analysis(
        "KEY-123",
        "RUN-20261119-111001",
        tmp_path,
        use_openai=False,
        agent_registry_path=registry,
        agent_cache_root=artifacts,
    )
    second = run_local_demo.run_jira_analysis(
        "KEY-123",
        "RUN-20261119-111002",
        tmp_path,
        use_openai=False,
        agent_registry_path=registry,
        agent_cache_root=artifacts,
    )

    expected = [
        "Agent 1 - Requirements",
        "Agent 2 - Scenarios",
        "Agent 3 - Test Cases",
    ]
    assert counts == {name: 1 for name in expected}
    assert first["agent_processing"]["status"] == "COMPLETED"
    assert first["agent_processing"]["generated_agents"] == expected
    assert second["agent_processing"]["status"] == "COMPLETED"
    assert second["agent_processing"]["reused_agents"] == expected
    assert second["agent_processing"]["generated_agents"] == []
    assert second["agent_processing"]["agent_statuses"] == {
        name: "REUSED" for name in expected
    }
    for artifact_key in ("requirements", "scenarios", "cases"):
        assert first[artifact_key] == second[artifact_key]
    saved_run = json.loads(
        (tmp_path / second["artifacts"]["run"]).read_text(encoding="utf-8")
    )
    assert saved_run["agent_processing"] == second["agent_processing"]

    with sqlite3.connect(registry) as connection:
        artifact_path = connection.execute(
            """SELECT artifact_path FROM agent_processing_registry
               WHERE agent_name='Agent 1 - Requirements'"""
        ).fetchone()[0]
    Path(artifact_path).write_text("tampered", encoding="utf-8")
    third = run_local_demo.run_jira_analysis(
        "KEY-123",
        "RUN-20261119-111003",
        tmp_path,
        use_openai=False,
        agent_registry_path=registry,
        agent_cache_root=artifacts,
    )
    assert counts == {
        "Agent 1 - Requirements": 2,
        "Agent 2 - Scenarios": 1,
        "Agent 3 - Test Cases": 1,
    }
    assert third["agent_processing"]["generated_agents"] == ["Agent 1 - Requirements"]
    assert third["agent_processing"]["reused_agents"] == [
        "Agent 2 - Scenarios",
        "Agent 3 - Test Cases",
    ]


def test_changed_jira_input_regenerates_agents_1_to_3(tmp_path, monkeypatch):
    issue = _issue()

    class FakeJiraClient:
        def fetch_issue(self, issue_key):
            assert issue_key == "KEY-123"
            return deepcopy(issue)

    monkeypatch.setattr(run_local_demo, "JiraMCPIssueClient", FakeJiraClient)
    _disable_agent4(monkeypatch)
    counts = _count_agent_runs(monkeypatch)
    registry = tmp_path / "cache" / "registry.sqlite3"
    artifacts = tmp_path / "cache" / "artifacts"
    common = {
        "output_root": tmp_path,
        "use_openai": False,
        "agent_registry_path": registry,
        "agent_cache_root": artifacts,
    }

    run_local_demo.run_jira_analysis("KEY-123", "RUN-20261119-111101", **common)
    issue["acceptance_criteria"] = ["The selected flight is displayed with its fare."]
    changed = run_local_demo.run_jira_analysis(
        "KEY-123", "RUN-20261119-111102", **common
    )

    expected = [
        "Agent 1 - Requirements",
        "Agent 2 - Scenarios",
        "Agent 3 - Test Cases",
    ]
    assert counts == {name: 2 for name in expected}
    assert changed["agent_processing"]["status"] == "COMPLETED"
    assert changed["agent_processing"]["generated_agents"] == expected
    assert changed["agent_processing"]["reused_agents"] == []
    assert changed["agent_processing"]["agent_statuses"] == {
        name: "GENERATED" for name in expected
    }


def test_parser_policy_upgrade_does_not_reuse_old_analysis(tmp_path, monkeypatch):
    class FakeJiraClient:
        def fetch_issue(self, issue_key):
            return deepcopy(_issue())

    monkeypatch.setattr(run_local_demo, "JiraMCPIssueClient", FakeJiraClient)
    _disable_agent4(monkeypatch)
    counts = _count_agent_runs(monkeypatch)
    current_policy = run_local_demo.AGENT_POLICY_VERSION
    monkeypatch.setattr(run_local_demo, "AGENT_POLICY_VERSION", "agents-1-to-3-2.8")
    run_local_demo.run_jira_analysis("KEY-123", "RUN-20261126-101801", tmp_path, use_openai=False)
    monkeypatch.setattr(run_local_demo, "AGENT_POLICY_VERSION", current_policy)
    upgraded = run_local_demo.run_jira_analysis("KEY-123", "RUN-20261126-101802", tmp_path, use_openai=False)
    assert current_policy != "agents-1-to-3-2.8"
    assert all(count == 2 for count in counts.values())
    assert upgraded["agent_processing"]["reused_agents"] == []
