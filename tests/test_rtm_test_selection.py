import pytest

from agent_platform.services.rtm_test_selection import select_test_cases


CASES = [
    {"id": "TC-1", "priority": "P1", "suite_tags": ["SMOKE"]},
    {"id": "TC-2", "priority": "P2", "groups": ["SANITY"]},
    {"id": "TC-3", "priority": "P2", "tags": ["REGRESSION"]},
    {"id": "TC-4", "priority": "P2"},
    {"id": "TC-5", "priority": "P1", "tags": ["SMOKE"]},
]
RTM = {
    "rows": [
        {"requirement_id": "REQ-1", "test_case_ids": ["TC-1", "TC-3"]},
        {"requirement_id": "REQ-2", "test_case_ids": ["TC-2", "TC-4"]},
    ],
    "defect_mappings": {"BUG-1": ["TC-2"], "BUG-2": ["TC-3", "TC-5"]},
}


@pytest.mark.parametrize(
    ("suite", "expected"),
    [
        ("P1", ["TC-1"]),
        ("P2", ["TC-2", "TC-3", "TC-4"]),
        ("SMOKE", ["TC-1"]),
        ("SANITY", ["TC-2"]),
        ("REGRESSION", ["TC-3"]),
        ("DEFECT_RETEST", ["TC-2"]),
        ("SELECTED", ["TC-1", "TC-3"]),
    ],
)
def test_each_selector_returns_deterministic_rtm_backed_cases(suite, expected):
    kwargs = {"defect_ids": ["BUG-1"]} if suite == "DEFECT_RETEST" else {}
    kwargs.update({"requirement_ids": ["REQ-1"]} if suite == "SELECTED" else {})

    result = select_test_cases(CASES, RTM, suite, **kwargs)

    assert result["selected_ids"] == expected
    assert result["selected_ids"] == sorted(result["selected_ids"])
    assert "TC-5" not in result["selected_ids"]


def test_suite_selection_never_returns_cases_absent_from_rtm_rows():
    result = select_test_cases(CASES, RTM, "SMOKE")

    assert "TC-5" not in result["selected_ids"]
    assert {
        item["test_case_id"]: item["reason_code"] for item in result["excluded_ids"]
    }["TC-5"] == "NOT_IN_RTM"


def test_tag_based_suite_does_not_infer_missing_tags_and_reports_actionable_reason():
    untagged = [{"id": "TC-UNTAGGED", "priority": "P1"}]
    rtm = {"rows": [{"requirement_id": "REQ-1", "test_case_ids": ["TC-UNTAGGED"]}]}

    result = select_test_cases(untagged, rtm, "SMOKE")

    assert result["selected_ids"] == []
    assert result["no_match_reason"] and "add the requested suite tag" in result["no_match_reason"]
    assert result["excluded_ids"] == [{
        "test_case_id": "TC-UNTAGGED",
        "reason_code": "NO_EXPLICIT_SUITE_TAGS",
        "reason": (
            "Case has no explicit suite_tags, groups, or tags value for SMOKE; "
            "add an explicit suite tag to select it."
        ),
    }]


def test_explicit_case_selection_requires_explicit_mode_and_respects_requirement_links():
    result = select_test_cases(
        CASES,
        RTM,
        "SELECTED",
        test_case_ids=["TC-3", "TC-1"],
    )
    by_requirement = select_test_cases(CASES, RTM, "SELECTED", requirement_ids=["REQ-1"])
    constrained = select_test_cases(
        CASES,
        RTM,
        "P2",
        requirement_ids=["REQ-1"],
    )

    assert result["selected_ids"] == ["TC-1", "TC-3"]
    assert by_requirement["selected_ids"] == ["TC-1", "TC-3"]
    assert constrained["selected_ids"] == ["TC-3"]


def test_defect_retest_uses_explicit_rtm_defect_mapping_only():
    by_row = {
        "rows": [
            {"requirement_id": "REQ-1", "test_case_ids": ["TC-1", "TC-3"], "defect_ids": ["BUG-3"]}
        ]
    }
    singular_mapping = {
        "rows": [{"requirement_id": "REQ-1", "test_case_ids": ["TC-1"]}],
        "defect_mappings": [{"defect_id": "BUG-4", "test_case_id": "TC-1"}],
    }

    result = select_test_cases(CASES, by_row, "DEFECT_RETEST", defect_ids=["BUG-3"])
    mapped = select_test_cases(CASES, RTM, "DEFECT_RETEST", defect_ids=["BUG-2"])
    singular = select_test_cases(CASES, singular_mapping, "DEFECT_RETEST", defect_ids=["BUG-4"])

    assert result["selected_ids"] == ["TC-1", "TC-3"]
    assert mapped["selected_ids"] == ["TC-3"]
    assert "TC-5" not in mapped["selected_ids"]
    assert mapped["no_match_reason"] is None
    assert singular["selected_ids"] == ["TC-1"]


def test_regression_dependencies_are_added_with_a_distinct_reason_code():
    result = select_test_cases(
        CASES,
        RTM,
        "REGRESSION",
        dependency_ids=["TC-2", "TC-3"],
    )

    assert result["selected_ids"] == ["TC-2", "TC-3"]
    assert result["selection_reasons"] == [
        {"test_case_id": "TC-2", "reason_code": "DEPENDENCY_REGRESSION"},
        {"test_case_id": "TC-3", "reason_code": "DEPENDENCY_REGRESSION"},
    ]


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"test_case_ids": ["TC-UNKNOWN"]}, "unknown test-case ID"),
        ({"requirement_ids": ["REQ-UNKNOWN"]}, "unknown requirement ID"),
        ({"defect_ids": ["BUG-UNKNOWN"]}, "unknown defect ID"),
        ({"dependency_ids": ["TC-UNKNOWN"]}, "unknown dependency ID"),
    ],
)
def test_unknown_explicit_identifiers_are_rejected(kwargs, message):
    with pytest.raises(ValueError, match=message):
        select_test_cases(CASES, RTM, "P1", **kwargs)


def test_defect_retest_requires_requested_defect_ids():
    with pytest.raises(ValueError, match="requires at least one explicit defect_id"):
        select_test_cases(CASES, RTM, "DEFECT_RETEST")


def test_duplicate_case_ids_are_rejected_clearly():
    duplicated = [{"id": "TC-1"}, {"id": "TC-1"}]

    with pytest.raises(ValueError, match="Duplicate test-case ID: TC-1"):
        select_test_cases(duplicated, RTM, "P1")


def test_selected_mode_requires_explicit_case_or_requirement_ids():
    with pytest.raises(ValueError, match="SELECTED requires explicit"):
        select_test_cases(CASES, RTM, "SELECTED")


@pytest.mark.parametrize("priority", ["P0", "P1", "P2", "P3", "P4"])
def test_normalized_priority_suites_select_only_explicit_matching_priorities(priority):
    cases = [{"id": f"TC-{value}", "priority": f"p{value}"} for value in range(5)]
    rtm = {
        "rows": [{
            "requirement_id": "REQ-PRIORITY",
            "test_case_ids": [case["id"] for case in cases],
        }]
    }

    result = select_test_cases(cases, rtm, priority)

    assert result["selected_ids"] == [f"TC-{priority[1:]}"]


def test_explicit_multi_priority_filter_supports_suite_and_custom_modes():
    cases = [
        {"id": "TC-P1", "priority": "P1"},
        {"id": "TC-P2", "priority": "P2"},
        {"id": "TC-P3", "priority": "P3"},
    ]
    rtm = {
        "rows": [{
            "requirement_id": "REQ-PRIORITY",
            "test_case_ids": [case["id"] for case in cases],
        }]
    }

    combined_suite = select_test_cases(cases, rtm, "p2+p1")
    custom = select_test_cases(cases, rtm, "CUSTOM", priorities=["P1", "p2"])

    assert combined_suite["suite"] == "P1+P2"
    assert combined_suite["selected_ids"] == ["TC-P1", "TC-P2"]
    assert custom["selected_ids"] == ["TC-P1", "TC-P2"]
    assert select_test_cases(
        [{"id": "TC-UNKNOWN-PRIORITY", "priority": "Critical"}],
        {"rows": [{"requirement_id": "REQ-X", "test_case_ids": ["TC-UNKNOWN-PRIORITY"]}]},
        "P0",
    )["selected_ids"] == []


def test_all_and_custom_modes_require_explicit_request():
    cases = [{"id": "TC-1", "priority": "P1"}, {"id": "TC-2", "priority": "P2"}]
    rtm = {"rows": [{"requirement_id": "REQ-1", "test_case_ids": ["TC-1", "TC-2"]}]}

    assert select_test_cases(cases, rtm, "ALL")["selected_ids"] == ["TC-1", "TC-2"]
    assert select_test_cases(cases, rtm, "CUSTOM", priorities=["P2"])["selected_ids"] == ["TC-2"]
    with pytest.raises(ValueError, match="CUSTOM requires"):
        select_test_cases(cases, rtm, "CUSTOM")


def test_safe_tag_expressions_match_explicit_tags_without_eval():
    cases = [
        {"id": "TC-SMOKE", "tags": ["@smoke", "@priority_p1"]},
        {"id": "TC-DATABASE", "suite_tags": ["@smoke", "@database"]},
        {"id": "TC-OTHER", "tags": ["regression"]},
    ]
    rtm = {"rows": [{"requirement_id": "REQ-1", "test_case_ids": [
        case["id"] for case in cases
    ]}]}

    result = select_test_cases(
        cases,
        rtm,
        "ALL",
        tag_expression="@smoke and not @database",
    )
    combined = select_test_cases(
        cases,
        rtm,
        "CUSTOM",
        tag_expression="@smoke and @priority_p1",
    )

    assert result["selected_ids"] == ["TC-SMOKE"]
    assert combined["selected_ids"] == ["TC-SMOKE"]


def test_unsupported_tag_expression_syntax_is_rejected():
    with pytest.raises(ValueError, match="Unsupported tag-expression syntax"):
        select_test_cases(
            CASES,
            RTM,
            "ALL",
            tag_expression="@smoke or __import__('os').system('whoami')",
        )


@pytest.mark.parametrize(
    "kwargs",
    [
        {"test_case_ids": 7},
        {"test_case_ids": {"TC-1": True}},
        {"test_case_ids": ["TC-1", 7]},
        {"requirement_ids": ["REQ-1", None]},
        {"dependency_ids": ["TC-1", False]},
    ],
)
def test_malformed_explicit_identifier_inputs_fail_closed(kwargs):
    with pytest.raises(ValueError, match="identifiers"):
        select_test_cases(CASES, RTM, "P1", **kwargs)


def test_explicit_unmapped_case_id_fails_closed():
    with pytest.raises(ValueError, match="not linked by any RTM row"):
        select_test_cases(CASES, RTM, "P1", test_case_ids=["TC-5"])


def test_declared_dependencies_keep_regression_reason_for_any_suite():
    result = select_test_cases(CASES, RTM, "P1", dependency_ids=["TC-2"])

    assert result["selected_ids"] == ["TC-1", "TC-2"]
    assert {
        item["test_case_id"]: item["reason_code"]
        for item in result["selection_reasons"]
    }["TC-2"] == "DEPENDENCY_REGRESSION"
