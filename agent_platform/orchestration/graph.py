from __future__ import annotations

import json
from datetime import datetime
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from agent_platform.agents.automation_agent import AutomationAgent
from agent_platform.agents.report_agent import ReportAgent
from agent_platform.agents.requirement_agent import RequirementAgent
from agent_platform.agents.test_case_agent import TestCaseAgent
from agent_platform.agents.test_generation_agent import TestGenerationAgent
from agent_platform.config import (
    LIVE_BOOKING_ENABLED,
    LIVE_IRCTC_ENABLED,
    LIVE_JIRA_ENABLED,
    LIVE_LOGIN_POPUP_ENABLED,
    LIVE_OPENAI_ENABLED,
    LIVE_PAYMENT_ENABLED,
    LIVE_SEARCH_ENABLED,
    OPENAI_MODEL,
)
from agent_platform.guardrails.input_validation import validate_run_id, validate_story_id
from agent_platform.models import (
    AnalysisStatement,
    CaseRecord,
    Requirement,
    Scenario,
    SourceSections,
)
from agent_platform.services.agent_analysis_cache import AgentAnalysisCache
from agent_platform.services.priority_policy import (
    apply_priority_policy,
    validate_priority_metadata,
)
from agent_platform.services.story_identity import StoryVersion, explicit_labels

AGENT_POLICY_VERSION = "agents-1-to-3-2.9"
ARTIFACT_SCHEMA_VERSION = "2.0"


class WorkflowState(TypedDict, total=False):
    run_id: str
    story_id: str
    selected_stories: list[str]
    mode: str
    browser: str
    story_summary: str
    story_description: str
    acceptance_criteria: list[str]
    business_rules: list[str]
    dependencies: list[str]
    test_data: dict[str, Any]
    use_openai: bool
    source_issue: dict[str, Any] | None
    baseline_run: dict[str, Any] | None
    created_at: str
    analysis_model: str
    requirement_summary: str
    requirement_clarifications: list[str]
    technical_requirements: list[dict[str, Any]]
    ambiguities: list[dict[str, Any]]
    source_metadata: list[dict[str, Any]]
    source_statements: list[dict[str, Any]]
    source_sections: dict[str, Any]
    project_test_policy: list[str]
    execution_policy: dict[str, Any]
    requirement_counts: dict[str, int]
    requirements: list[dict[str, Any]]
    requirements_to_process: list[str]
    reused_requirements: list[str]
    reused_scenarios: list[str]
    reused_cases: list[str]
    scenarios: list[dict[str, Any]]
    scenario_quality_warnings: list[dict[str, str]]
    cases: list[dict[str, Any]]
    automation: dict[str, Any]
    execution: dict[str, Any]
    report: dict[str, Any]
    status: str
    result: dict[str, Any]


class TestOpsGraph:
    __test__ = False

    def __init__(
        self,
        identity: StoryVersion | None = None,
        fixture: dict | None = None,
        agent_cache: AgentAnalysisCache | None = None,
    ) -> None:
        self.identity = identity
        self.fixture = fixture
        self.agent_cache = agent_cache
        self.requirement_agent = RequirementAgent()
        self.scenario_agent = TestGenerationAgent()
        self.case_agent = TestCaseAgent()
        self.automation_agent = AutomationAgent()
        self.report_agent = ReportAgent()

        workflow = StateGraph(WorkflowState)
        workflow.add_node("validate_request", self._validate_request)
        workflow.add_node("agent_1_requirements", self._agent_1_requirements)
        workflow.add_node("agent_2_scenarios", self._agent_2_scenarios)
        workflow.add_node("agent_3_test_cases", self._agent_3_test_cases)
        workflow.add_node("agent_4_automation_plan", self._agent_4_automation_plan)
        workflow.add_node("agent_6_reporting", self._agent_6_reporting)
        workflow.add_edge(START, "validate_request")
        workflow.add_edge("validate_request", "agent_1_requirements")
        workflow.add_edge("agent_1_requirements", "agent_2_scenarios")
        workflow.add_edge("agent_2_scenarios", "agent_3_test_cases")
        workflow.add_edge("agent_3_test_cases", "agent_4_automation_plan")
        workflow.add_edge("agent_4_automation_plan", "agent_6_reporting")
        workflow.add_edge("agent_6_reporting", END)
        self._workflow = workflow.compile()

    def invoke(self, state: dict[str, Any]) -> dict[str, Any]:
        final_state = self._workflow.invoke(state)
        return final_state["result"]

    @staticmethod
    def _validate_request(state: WorkflowState) -> dict[str, Any]:
        selected_stories = state.get("selected_stories") or ["KEY-1"]
        if not isinstance(selected_stories, list) or not selected_stories:
            raise ValueError("selected_stories must be a non-empty list")
        story_id = validate_story_id(selected_stories[0])
        run_id = state.get("run_id") or datetime.now().strftime("RUN-%Y%m%d-%H%M%S")
        return {
            "story_id": story_id,
            "selected_stories": [story_id],
            "run_id": validate_run_id(run_id),
            "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "analysis_model": (
                OPENAI_MODEL if state.get("use_openai", False) else "Deterministic local"
            ),
        }

    def _agent_1_requirements(self, state: WorkflowState) -> dict[str, Any]:
        if self.fixture is not None:
            data = {field: self.fixture[field] for field in (
                "requirement_summary", "requirement_clarifications", "technical_requirements",
                "ambiguities", "source_metadata", "source_statements", "source_sections",
                "project_test_policy", "requirement_counts", "requirements",
            ) if field in self.fixture}
            incremental = self._identify_requirements(state, data["requirements"])
            data.update(incremental)
            return data
        dependencies: dict[str, Any] = {}
        data = (
            self.agent_cache.load("Agent 1 - Requirements", dependencies, _validate_agent1)
            if self.agent_cache
            else None
        )
        if data is None:
            try:
                result = self.requirement_agent.run(
                    state["story_id"],
                    state.get("story_summary", "IRCTC Air flight search and validation"),
                    state.get("story_description", ""),
                    state.get("acceptance_criteria", []),
                    state.get("business_rules", []),
                    state.get("dependencies", []),
                    use_openai=state.get("use_openai", False),
                )
            except Exception:
                if self.agent_cache:
                    self.agent_cache.fail("Agent 1 - Requirements", dependencies)
                raise
            items = [item.model_dump() for item in result.requirements]
            data = {
                "requirement_summary": result.summary,
                "requirement_clarifications": result.clarifications,
                "technical_requirements": [
                    item.model_dump() for item in result.technical_requirements
                ],
                "ambiguities": [item.model_dump() for item in result.ambiguities],
                "source_metadata": [item.model_dump() for item in result.source_metadata],
                "source_statements": [item.model_dump() for item in result.source_statements],
                "source_sections": result.source_sections.model_dump(),
                "project_test_policy": result.project_test_policy,
                "requirement_counts": result.counts,
                "requirements": items,
            }
            if self.agent_cache:
                self.agent_cache.save(
                    "Agent 1 - Requirements", dependencies, data, _validate_agent1
                )
        items = data["requirements"]
        incremental = self._identify_requirements(state, items)
        data.update(incremental)
        return data

    def _identify_requirements(self, state: WorkflowState, items: list[dict]) -> dict[str, list[str]]:
        if self.identity:
            labels = explicit_labels([
                *state.get("acceptance_criteria", []), *state.get("business_rules", []),
                *state.get("story_description", "").splitlines(),
            ])
            before = [item["id"] for item in items]
            self.identity.requirements(items, labels)
            change_manifest = self.identity.manifest()
            impacted = set(change_manifest["impacted_requirement_ids"])
            reused = set(change_manifest["reused_requirements_without_reprocessing"])

            baseline = (state.get("baseline_run") or {})
            baseline_requirements = {
                str(item.get("id")): item
                for item in baseline.get("requirements", [])
                if isinstance(item, dict) and item.get("id")
            }
            for item in items:
                uid = str(item.get("id") or "")
                if uid in reused:
                    baseline_item = baseline_requirements.get(uid)
                    if baseline_item:
                        item.clear()
                        item.update(json.loads(json.dumps(baseline_item)))

            state["requirements_to_process"] = [
                uid for uid in impacted if uid in {str(item.get("id")) for item in items}
            ]
            state["reused_requirements"] = sorted(reused)
            self._check_fixture_ids(before, items)
            return {
                "requirements_to_process": [
                    uid for uid in impacted if uid in {str(item.get("id")) for item in items}
                ],
                "reused_requirements": sorted(reused),
            }
        return {"requirements_to_process": [], "reused_requirements": []}

    @staticmethod
    def _scenario_semantically_equal(current: dict[str, Any], baseline: dict[str, Any]) -> bool:
        fields = (
            "kind", "name", "description", "requirement_ids", "acceptance_criteria_ids",
            "business_rule_ids", "expected_behavior", "preconditions", "status",
            "priority", "priority_reason", "priority_source", "primary_testing_type",
            "secondary_testing_types",
        )
        return all(current.get(field) == baseline.get(field) for field in fields)

    @staticmethod
    def _case_semantically_equal(current: dict[str, Any], baseline: dict[str, Any]) -> bool:
        fields = (
            "scenario_id", "requirement_ids", "acceptance_criteria_ids", "business_rule_ids",
            "title", "objective", "category", "testing_type", "priority", "prerequisites",
            "priority_rationale", "priority_reason", "priority_source", "primary_testing_type",
            "secondary_testing_types",
            "test_data", "steps", "expected_result", "automation_classification",
            "automation_candidate", "status", "clarification", "remarks",
        )
        return all(current.get(field) == baseline.get(field) for field in fields)

    def _check_fixture_ids(self, before: list[str], items: list[dict]) -> None:
        if self.fixture is not None and before != [item["id"] for item in items]:
            raise ValueError("Pinned fixture IDs conflict with the active story version; use an isolated output root.")

    def _agent_2_scenarios(self, state: WorkflowState) -> dict[str, Any]:
        if self.fixture is not None:
            items = self.fixture["scenarios"]
            if self.identity:
                before = [item["id"] for item in items]
                self.identity.scenarios(items, {})
                self._check_fixture_ids(before, items)
            return {"scenarios": items, "scenario_quality_warnings": self.fixture.get("scenario_quality_warnings", []), "reused_scenarios": []}
        dependencies = {
            "requirements": state["requirements"],
            "ambiguities": state.get("ambiguities", []),
        }
        data = (
            self.agent_cache.load("Agent 2 - Scenarios", dependencies, _validate_agent2)
            if self.agent_cache
            else None
        )
        generated = data is None
        if data is None:
            requirements = [Requirement.model_validate(item) for item in state["requirements"]]
            try:
                scenarios = self.scenario_agent.run(
                    state["story_id"],
                    requirements,
                    ambiguities=[
                        AnalysisStatement.model_validate(item)
                        for item in state.get("ambiguities", [])
                    ],
                    use_openai=state.get("use_openai", False),
                )
            except Exception:
                if self.agent_cache:
                    self.agent_cache.fail("Agent 2 - Scenarios", dependencies)
                raise
            data = {
                "scenarios": [item.model_dump() for item in scenarios],
                "scenario_quality_warnings": [
                    dict(w) for w in self.scenario_agent.last_quality_warnings
                ],
            }
        for item in data["scenarios"]:
            scenario = apply_priority_policy(
                state["story_id"],
                Scenario.model_validate(item),
            )
            normalized = scenario.model_dump()
            item.clear()
            item.update(normalized)
            validate_priority_metadata(item)
        before = [item["id"] for item in data["scenarios"]]
        if self.identity:
            self.identity.scenarios(
                data["scenarios"],
                self.scenario_agent.identity_keys if generated else {},
            )
            stable = {
                old_id: item["id"]
                for old_id, item in zip(before, data["scenarios"])
            }
            for warning in data["scenario_quality_warnings"]:
                if warning.get("scenario_id") in stable:
                    warning["scenario_id"] = stable[warning["scenario_id"]]

            reused_requirement_ids = set(state.get("reused_requirements", []))
            baseline_scenarios = {
                str(item.get("id")): item
                for item in (state.get("baseline_run") or {}).get("scenarios", [])
                if isinstance(item, dict) and item.get("id")
            }
            reused_scenario_ids = []
            for item in data["scenarios"]:
                uid = str(item.get("id") or "")
                requirement_ids = set(item.get("requirement_ids", []))
                baseline_item = baseline_scenarios.get(uid)
                if (
                    requirement_ids
                    and requirement_ids.issubset(reused_requirement_ids)
                    and baseline_item
                    and self._scenario_semantically_equal(item, baseline_item)
                ):
                    item.clear()
                    item.update(json.loads(json.dumps(baseline_item)))
                    reused_scenario_ids.append(uid)
            state["reused_scenarios"] = sorted(set(reused_scenario_ids))
        if generated and self.agent_cache:
            # Store the agent's output before run-specific identity assignment.
            raw_data = {
                "scenarios": [item.model_dump() for item in scenarios],
                "scenario_quality_warnings": [
                    dict(w) for w in self.scenario_agent.last_quality_warnings
                ],
            }
            self.agent_cache.save(
                "Agent 2 - Scenarios", dependencies, raw_data, _validate_agent2
            )
        data["reused_scenarios"] = sorted(set(state.get("reused_scenarios", [])))
        return data

    def _agent_3_test_cases(self, state: WorkflowState) -> dict[str, Any]:
        if self.fixture is not None:
            items = self.fixture["cases"]
            for item in items:
                item.setdefault("testing_type", item.get("category") or "Functional")
            if self.identity:
                before = [item["id"] for item in items]
                self.identity.cases(items)
                self._check_fixture_ids(before, items)
            return {"cases": items, "reused_cases": []}
        dependencies = {
            "requirements": state["requirements"],
            "scenarios": state["scenarios"],
            "source_sections": state.get("source_sections", {}),
        }
        data = (
            self.agent_cache.load("Agent 3 - Test Cases", dependencies, _validate_agent3)
            if self.agent_cache
            else None
        )
        if data is None:
            scenarios = [Scenario.model_validate(item) for item in state["scenarios"]]
            try:
                cases = self.case_agent.run(
                    state["story_id"],
                    scenarios,
                    state.get("test_data", {}),
                    source_sections=SourceSections.model_validate(
                        state.get("source_sections", {})
                    ),
                    use_openai=state.get("use_openai", False),
                    allow_feature_examples=(
                        not bool(state.get("source_issue"))
                        or any(
                            phrase in " ".join([
                                state.get("story_description", ""),
                                *state.get("acceptance_criteria", []),
                                *state.get("business_rules", []),
                            ]).casefold()
                            for phrase in (
                                "feature examples",
                                "scenario outline examples",
                                "visible scenario outline",
                            )
                        )
                    ),
                )
            except Exception:
                if self.agent_cache:
                    self.agent_cache.fail("Agent 3 - Test Cases", dependencies)
                raise
            items = [item.model_dump() for item in cases]
            data = {"cases": items}
            if self.agent_cache:
                self.agent_cache.save(
                    "Agent 3 - Test Cases", dependencies, data, _validate_agent3
                )
        items = data["cases"]
        scenarios_by_id = {
            scenario.id: scenario
            for scenario in (
                Scenario.model_validate(item) for item in state["scenarios"]
            )
        }
        for item in items:
            item.setdefault("testing_type", item.get("category") or "Functional")
            scenario = scenarios_by_id.get(item.get("scenario_id"))
            if scenario is None:
                raise ValueError(
                    f"Priority quality gate cannot resolve case scenario: {item.get('scenario_id')}"
                )
            item.update(
                {
                    "priority": scenario.priority,
                    "priority_rationale": scenario.priority_reason,
                    "priority_reason": scenario.priority_reason,
                    "priority_source": scenario.priority_source,
                    "primary_testing_type": scenario.primary_testing_type,
                    "secondary_testing_types": scenario.secondary_testing_types,
                }
            )
            validate_priority_metadata(item)
        if self.identity:
            self.identity.cases(items)

            reused_scenario_ids = set(state.get("reused_scenarios", []))
            baseline_cases = {
                str(item.get("id")): item
                for item in (state.get("baseline_run") or {}).get("cases", [])
                if isinstance(item, dict) and item.get("id")
            }
            reused_case_ids = []
            for item in items:
                uid = str(item.get("id") or "")
                baseline_item = baseline_cases.get(uid)
                if (
                    item.get("scenario_id") in reused_scenario_ids
                    and baseline_item
                    and self._case_semantically_equal(item, baseline_item)
                ):
                    item.clear()
                    item.update(json.loads(json.dumps(baseline_item)))
                    reused_case_ids.append(uid)
            state["reused_cases"] = sorted(set(reused_case_ids))
            data["reused_cases"] = sorted(set(reused_case_ids))
        else:
            data["reused_cases"] = []
        return data

    def _agent_4_automation_plan(self, state: WorkflowState) -> dict[str, Any]:
        plan = self.automation_agent.run(state["story_id"], state["cases"])
        structurally_possible = any(
            case.get("status") == "Ready"
            and case.get("automation_candidate") is True
            and case.get("automation_classification") in {
                "Automatable", "Live-Inventory Dependent", "Database Dependent",
            }
            for case in state["cases"]
        )
        planning_status = "AUTOMATION_PLAN_PENDING" if structurally_possible else "NOT_STARTED"
        return {
            "automation": {
                **plan.__dict__,
                "eligibility_status": (
                    "PER_CASE_ASSESSMENT_PENDING" if structurally_possible else "NO_ELIGIBLE_CASES"
                ),
                "planning_status": planning_status,
                "auto_approval_status": "NOT_EVALUATED",
                "package_status": "NO_PACKAGE",
            },
            "execution": {
                "story_id": state["story_id"],
                "browser": state.get("browser", "chrome"),
                "status": "NOT_STARTED" if structurally_possible else "NOT_ELIGIBLE",
                "live_execution": False,
                "execution_mode": "NOT_STARTED",
                "log_path": f"runs/{state['run_id']}/execution.log",
                "defects": [],
                "defect_assessment": (
                    "Agent 4 per-case eligibility and package planning are pending."
                    if structurally_possible else
                    "No structurally possible Agent 4 case was found in the initial graph result."
                ),
            },
        }

    def _agent_6_reporting(self, state: WorkflowState) -> dict[str, Any]:
        report = self.report_agent.run(
            state["story_id"],
            {
                "requirements": [item["id"] for item in state["requirements"]],
                "cases": len(state["cases"]),
                "status": state["execution"]["status"],
            },
        )
        result = {
            "run_id": state["run_id"],
            "story_id": state["story_id"],
            "mode": state.get("mode", "replay"),
            "created_at": state["created_at"],
            "source_issue": state.get("source_issue"),
            "analysis_model": state["analysis_model"],
            "artifact_schema_version": ARTIFACT_SCHEMA_VERSION,
            "agent_policy_version": AGENT_POLICY_VERSION,
            "prompt_version": AGENT_POLICY_VERSION,
            "requirement_summary": state["requirement_summary"],
            "requirement_clarifications": state["requirement_clarifications"],
            "technical_requirements": state.get("technical_requirements", []),
            "ambiguities": state.get("ambiguities", []),
            "source_metadata": state.get("source_metadata", []),
            "source_statements": state.get("source_statements", []),
            "source_sections": state.get("source_sections", {}),
            "project_test_policy": list(dict.fromkeys([
                *state.get("project_test_policy", []),
                "Live Jira, OpenAI, IRCTC search, login-popup handling, booking, and payment are separately feature-gated.",
                "Replay execution is not live execution.",
            ])),
            "execution_policy": {
                "live_execution_permitted": LIVE_IRCTC_ENABLED,
                "live_jira_permitted": LIVE_JIRA_ENABLED,
                "live_openai_permitted": LIVE_OPENAI_ENABLED,
                "live_irctc_permitted": LIVE_IRCTC_ENABLED,
                "live_search_permitted": LIVE_SEARCH_ENABLED,
                "live_login_permitted": LIVE_LOGIN_POPUP_ENABLED,
                "live_passenger_permitted": False,
                "live_booking_permitted": LIVE_BOOKING_ENABLED,
                "live_payment_permitted": LIVE_PAYMENT_ENABLED,
                "live_cancellation_permitted": False,
                "live_refund_permitted": False,
                "classification": "LIVE_CAPABLE_SEPARATE_APPROVAL_REQUIRED" if LIVE_IRCTC_ENABLED else "REPLAY_OR_DISCOVERY_ONLY",
            },
            "requirement_counts": state.get("requirement_counts", {}),
            "requirements": state["requirements"],
            "scenarios": state["scenarios"],
            "scenario_quality_warnings": state.get("scenario_quality_warnings", []),
            "cases": state["cases"],
            "incremental_processing": {
                "requirements_added_or_modified": state.get("requirements_to_process", []),
                "requirements_reused": state.get("reused_requirements", []),
                "scenarios_reused": state.get("reused_scenarios", []),
                "test_cases_reused": state.get("reused_cases", []),
                "baseline_run_id": (state.get("baseline_run") or {}).get("run_id"),
            },
            "automation": state["automation"],
            "execution": state["execution"],
            "report": report.__dict__,
            "status": (
                "AUTOMATION_PLAN_PENDING"
                if state["automation"].get("planning_status") == "AUTOMATION_PLAN_PENDING"
                else "NOT_ELIGIBLE"
            ),
        }
        return {"report": report.__dict__, "result": result}


def _validate_agent1(data: dict[str, Any]) -> None:
    required = {
        "requirement_summary", "requirement_clarifications", "technical_requirements",
        "ambiguities", "source_metadata", "source_statements", "source_sections",
        "project_test_policy", "requirement_counts", "requirements",
    }
    if not required.issubset(data):
        raise ValueError("Incomplete Agent 1 cache artifact.")
    if not isinstance(data["requirement_summary"], str):
        raise ValueError("Invalid Agent 1 requirement summary.")
    for field in ("requirement_clarifications", "technical_requirements", "ambiguities",
                  "source_metadata", "source_statements", "project_test_policy", "requirements"):
        if not isinstance(data[field], list):
            raise ValueError(f"Invalid Agent 1 field: {field}")
    if not isinstance(data["requirement_counts"], dict) or any(
        not isinstance(key, str) or type(value) is not int
        for key, value in data["requirement_counts"].items()
    ):
        raise ValueError("Invalid Agent 1 requirement counts.")
    for item in data["requirements"]:
        Requirement.model_validate(item)
    for field in ("technical_requirements", "ambiguities", "source_metadata", "source_statements"):
        for item in data[field]:
            AnalysisStatement.model_validate(item)
    SourceSections.model_validate(data["source_sections"])


def _validate_agent2(data: dict[str, Any]) -> None:
    if not isinstance(data.get("scenarios"), list) or not isinstance(
        data.get("scenario_quality_warnings", []), list
    ):
        raise ValueError("Incomplete Agent 2 cache artifact.")
    for item in data["scenarios"]:
        Scenario.model_validate(item)
    if any(not isinstance(item, dict) for item in data.get("scenario_quality_warnings", [])):
        raise ValueError("Invalid Agent 2 scenario quality warnings.")


def _validate_agent3(data: dict[str, Any]) -> None:
    if not isinstance(data.get("cases"), list):
        raise ValueError("Incomplete Agent 3 cache artifact.")
    for item in data["cases"]:
        CaseRecord.model_validate(item)


def build_graph(
    identity: StoryVersion | None = None,
    fixture: dict | None = None,
    agent_cache: AgentAnalysisCache | None = None,
) -> TestOpsGraph:
    return TestOpsGraph(identity, fixture, agent_cache)
