from __future__ import annotations

import re
from dataclasses import dataclass

_UNSAFE_SCRIPT_CONTENT = re.compile(
    r"\b(payment|pay|checkout|cancel|cancellation|refund|purchase)\b"
    r"|\b(?:complete|confirm|submit|place)\s+(?:the\s+)?(?:booking|reservation)\b"
    r"|\b(?:enter|type|submit|provide|fill)\s+(?:the\s+)?(?:login\s+)?"
    r"(?:credentials|password|username)\b"
    r"|\bbook\s+(?:a|the|one|flight|ticket)\b",
    re.IGNORECASE,
)


@dataclass
class AutomationPlan:
    story_id: str
    impact_summary: str
    file_list: list[str]
    status: str = "planned"
    script_preview: str = ""
    script_case_ids: list[str] | None = None


class AutomationAgent:
    def run(self, story_id: str, cases: list[dict]) -> AutomationPlan:
        feature_lines = [
            f"Feature: Test automation preview for {story_id}",
            "  # Review and map these steps to approved step definitions before execution.",
        ]
        included_case_ids: list[str] = []
        for case in cases:
            if case.get("status") != "Ready":
                continue
            steps = case.get("steps") or []
            if not steps:
                continue
            text = " ".join(
                [
                    str(case.get("title", "")),
                    str(case.get("objective", "")),
                    *(
                        str(step.get(field, ""))
                        for step in steps
                        for field in ("action", "expected_observation")
                    ),
                ]
            )
            if _UNSAFE_SCRIPT_CONTENT.search(text):
                continue
            included_case_ids.append(str(case.get("id", "")))
            feature_lines.extend(
                [
                    "",
                    f"  # Test Case: {case.get('id', '')}",
                    f"  Scenario: {self._gherkin_text(case.get('title') or case.get('id'))}",
                ]
            )
            for step in steps:
                action = self._gherkin_text(step.get("action", ""))
                expected = self._gherkin_text(step.get("expected_observation", ""))
                if action:
                    feature_lines.append(f"    When {action}")
                if expected:
                    feature_lines.append(f"    Then {expected}")

        if not included_case_ids:
            feature_lines.append("  # No execution-ready and in-scope test cases were available.")
        return AutomationPlan(
            story_id=story_id,
            impact_summary=(
                f"Created a Gherkin preview for {len(included_case_ids)} Ready, in-scope test case(s). "
                "The preview is not applied to Java and needs approved step-definition mapping."
            ),
            file_list=["java-automation/pom.xml", "java-automation/src/test/resources/features/IRCTCAirBooking.feature"],
            status="plan_only",
            script_preview="\n".join(feature_lines) + "\n",
            script_case_ids=included_case_ids,
        )

    @staticmethod
    def _gherkin_text(value: object) -> str:
        return " ".join(str(value or "").replace("|", " ").split())
