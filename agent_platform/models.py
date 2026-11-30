from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


RequirementType = Literal["FR", "NFR", "AC", "BR", "DEP"]
RequirementStatus = Literal["Ready", "Needs clarification"]
ScenarioKind = Literal["Functional", "Negative", "Boundary", "Integration", "Non-functional"]
StatementClassification = Literal[
    "USER_STORY",
    "BUSINESS_OBJECTIVE",
    "DESCRIPTION",
    "FUNCTIONAL_REQUIREMENT",
    "NON_FUNCTIONAL_REQUIREMENT",
    "ACCEPTANCE_CRITERION",
    "BUSINESS_RULE",
    "DEPENDENCY",
    "TEST_EVIDENCE_REQUIREMENT",
    "AUTOMATION_REQUIREMENT",
    "REPORTING_REQUIREMENT",
    "TEST_DATA_CONTRACT",
    "OUT_OF_SCOPE",
    "SOURCE_METADATA",
    "AMBIGUITY",
]
TestDataSource = Literal[
    "FEATURE_EXAMPLES",
    "WORKBOOK_VERIFIED",
    "GENERATED_RELATIVE_DATE",
    "DYNAMIC_RUNTIME",
    "CONFIGURATION",
    "REPLAY_FIXTURE",
    "NEEDS_CLARIFICATION",
    "WORKBOOK",
    "FIXTURE",
    "JIRA",
]
Priority = Literal["P1", "P2", "P3"]
AutomationClassification = Literal[
    "Automatable",
    "Partially Automatable",
    "Manual",
    "Blocked",
    "Live-Inventory Dependent",
    "Database Dependent",
]


class StoryInput(BaseModel):
    story_id: str
    summary: str
    description: str = ""
    acceptance_criteria: list[str] = Field(default_factory=list)
    business_rules: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    test_data: dict[str, Any] = Field(default_factory=dict)
    focus: str = ""


class Requirement(BaseModel):
    id: str
    requirement_type: RequirementType
    description: str
    source: str
    status: RequirementStatus = "Ready"
    clarification: str = ""
    classification: StatementClassification | None = None
    source_lineage: list[str] = Field(default_factory=list)
    legacy_id_mapping: list[str] = Field(default_factory=list)
    source_number: int | None = None


class NumberedSourceText(BaseModel):
    source_number: int | None = None
    text: str
    source_lineage: list[str] = Field(default_factory=list)


class SourceSections(BaseModel):
    summary: str = ""
    as_a: str = ""
    i_want: str = ""
    so_that: str = ""
    business_objective: str = ""
    description: str = ""
    acceptance_criteria: list[NumberedSourceText] = Field(default_factory=list)
    business_rules: list[NumberedSourceText] = Field(default_factory=list)
    ambiguities: list[NumberedSourceText] = Field(default_factory=list)
    test_data_contract: list[str] = Field(default_factory=list)
    technical_evidence_requirements: list[str] = Field(default_factory=list)
    automation_requirements: list[str] = Field(default_factory=list)
    reporting_requirements: list[str] = Field(default_factory=list)
    out_of_scope: list[str] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    priority: str = ""
    dependencies: list[str] = Field(default_factory=list)


class StoryTestDataContract(BaseModel):
    story_id: str
    scenario_outline: str
    fields: list[str] = Field(default_factory=list)
    example_rows: list[dict[str, str]] = Field(default_factory=list)
    source: TestDataSource = "FEATURE_EXAMPLES"


class AnalysisStatement(BaseModel):
    id: str
    classification: StatementClassification
    text: str
    source: str
    source_lineage: list[str] = Field(default_factory=list)
    legacy_id_mapping: list[str] = Field(default_factory=list)


class TestDataField(BaseModel):
    __test__ = False

    name: str
    source: TestDataSource
    value: str | int | bool | None = None
    rule: str | None = None
    required: bool = True
    runtime_variable: str | None = None


class TestDataStrategy(BaseModel):
    __test__ = False

    source: TestDataSource
    dataset_key: str = ""
    fields: list[TestDataField] = Field(default_factory=list)
    dataset_rows: list[dict[str, str]] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    generation_rule: str = ""
    prohibited_hardcoding: list[str] = Field(default_factory=list)
    validation_notes: list[str] = Field(default_factory=list)


class TestRequirements(BaseModel):
    story_id: str
    summary: str
    requirements: list[Requirement]
    clarifications: list[str] = Field(default_factory=list)
    technical_requirements: list[AnalysisStatement] = Field(default_factory=list)
    ambiguities: list[AnalysisStatement] = Field(default_factory=list)
    source_metadata: list[AnalysisStatement] = Field(default_factory=list)
    source_statements: list[AnalysisStatement] = Field(default_factory=list)
    source_sections: SourceSections = Field(default_factory=SourceSections)
    project_test_policy: list[str] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)


class Scenario(BaseModel):
    id: str
    kind: ScenarioKind
    name: str
    description: str
    requirement_ids: list[str] = Field(default_factory=list)
    acceptance_criteria_ids: list[str] = Field(default_factory=list)
    business_rule_ids: list[str] = Field(default_factory=list)
    priority: Priority = "P2"
    rationale: str = ""
    priority_reason: str = ""
    priority_source: str = ""
    primary_testing_type: str = ""
    secondary_testing_types: list[str] = Field(default_factory=list)
    preconditions: list[str] = Field(default_factory=list)
    expected_behavior: str = ""
    status: Literal["Ready", "Needs clarification", "Blocked"] = "Ready"
    automation_candidate: bool = False
    clarification: str = ""
    ambiguity_ids: list[str] = Field(default_factory=list)
    execution_profile: Literal["STANDARD", "LIVE_INVENTORY", "LOGIN_BOUNDARY"] = "STANDARD"


class TestStep(BaseModel):
    __test__ = False

    step_number: int = Field(ge=1)
    action: str
    expected_observation: str


class CaseRecord(BaseModel):
    id: str
    scenario_id: str
    requirement_ids: list[str] = Field(default_factory=list)
    acceptance_criteria_ids: list[str] = Field(default_factory=list)
    business_rule_ids: list[str] = Field(default_factory=list)
    title: str
    objective: str
    category: str = "Functional"
    testing_type: str = "Functional"
    priority: Priority = "P2"
    priority_rationale: str = ""
    priority_reason: str = ""
    priority_source: str = ""
    primary_testing_type: str = ""
    secondary_testing_types: list[str] = Field(default_factory=list)
    prerequisites: list[str] = Field(default_factory=list)
    test_data: dict[str, Any] = Field(default_factory=dict)
    test_data_strategy: TestDataStrategy | None = None
    steps: list[TestStep] = Field(default_factory=list)
    expected_result: str = ""
    automation_classification: AutomationClassification = "Blocked"
    automation_candidate: bool = False
    warnings: list[str] = Field(default_factory=list)
    status: Literal["Ready", "Needs clarification"] = "Needs clarification"
    clarification: str = ""
    remarks: str = ""


class RunState(BaseModel):
    run_id: str
    selected_stories: list[str] = Field(default_factory=list)
    status: Literal[
        "PENDING",
        "RUNNING",
        "COMPLETED",
        "COMPLETED_WITH_WARNINGS",
        "AUTOMATION_PLAN_NOT_CREATED",
        "COMPLETED_TO_AUTOMATION_PLAN",
        "AWAITING_AUTHENTICATED_APPROVAL",
        "BLOCKED",
        "FAILED",
    ] = "PENDING"
    mode: Literal["replay", "live", "historical"] = "replay"
    browser: str = "chrome"
    analysis_only: bool = False
    messages: list[str] = Field(default_factory=list)


class TestSelectionRequest(BaseModel):
    """Validated optional selection contract for Agent 5 replay execution."""

    __test__ = False
    model_config = ConfigDict(extra="forbid")

    suite: str
    test_case_ids: list[str] = Field(default_factory=list)
    requirement_ids: list[str] = Field(default_factory=list)
    defect_ids: list[str] = Field(default_factory=list)
    dependency_ids: list[str] = Field(default_factory=list)
    priorities: list[str] = Field(default_factory=list)
    tag_expression: str | None = None

    @field_validator("suite")
    @classmethod
    def validate_suite(cls, value: str) -> str:
        suite = value.strip().upper()
        supported = {
            "P0", "P1", "P2", "P3", "P4", "SMOKE", "SANITY", "REGRESSION",
            "DEFECT_RETEST", "SELECTED", "ALL", "CUSTOM",
        }
        if suite in supported:
            return suite
        priorities = suite.split("+")
        if len(priorities) > 1 and all(re.fullmatch(r"P[0-4]", item) for item in priorities):
            if len(priorities) != len(set(priorities)):
                raise ValueError("Priority suite must not contain duplicate priorities.")
            return "+".join(sorted(priorities, key=lambda item: int(item[1:])))
        raise ValueError(
            "Suite must be a supported selector or a P0-P4 combination such as P1+P2."
        )

    @field_validator("test_case_ids", "requirement_ids", "defect_ids", "dependency_ids")
    @classmethod
    def validate_unique_non_empty_ids(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip() for value in values if isinstance(value, str)]
        if len(cleaned) != len(values) or any(not value for value in cleaned):
            raise ValueError("Selection identifiers must be non-empty strings.")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Selection identifiers must not contain duplicates.")
        return cleaned

    @field_validator("priorities")
    @classmethod
    def validate_priorities(cls, values: list[str]) -> list[str]:
        cleaned = [value.strip().upper() for value in values if isinstance(value, str)]
        if len(cleaned) != len(values) or any(
            not re.fullmatch(r"P[0-4]", value) for value in cleaned
        ):
            raise ValueError("Priority filters must contain only P0, P1, P2, P3, or P4.")
        if len(cleaned) != len(set(cleaned)):
            raise ValueError("Priority filters must not contain duplicates.")
        return sorted(cleaned, key=lambda item: int(item[1:]))

    @field_validator("tag_expression")
    @classmethod
    def validate_tag_expression(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("A tag expression must be a non-empty string.")
        return value.strip() if value is not None else None

    @model_validator(mode="after")
    def validate_suite_filters(self) -> TestSelectionRequest:
        if self.suite == "SELECTED" and not (self.test_case_ids or self.requirement_ids):
            raise ValueError("SELECTED requires test_case_ids and/or requirement_ids.")
        if self.suite == "DEFECT_RETEST" and not self.defect_ids:
            raise ValueError("DEFECT_RETEST requires at least one defect_id.")
        if self.suite == "CUSTOM" and not (
            self.test_case_ids or self.requirement_ids or self.defect_ids
            or self.priorities or self.tag_expression
        ):
            raise ValueError("CUSTOM requires at least one explicit selection filter.")
        return self


class ApprovalRecord(BaseModel):
    reviewer: str = "system"
    decision: Literal["approved", "rejected", "pending"] = "pending"
    note: str = ""
    timestamp: str = ""
    source_hash: Optional[str] = None
    change_set_id: Optional[str] = None
