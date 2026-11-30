from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ExecutionResult:
    story_id: str
    browser: str
    status: str
    log_path: str
    defects: list[dict[str, str]]
    defect_assessment: str


class ExecutionAgent:
    def run(self, story_id: str, browser: str = "chrome", run_id: str | None = None) -> ExecutionResult:
        log_path = f"runs/{run_id}/execution.log" if run_id else f"runs/{story_id}/execution.log"
        return ExecutionResult(
            story_id=story_id,
            browser=browser,
            status="NOT_EXECUTED",
            log_path=log_path,
            defects=[],
            defect_assessment=(
                "Not assessed: replay mode does not execute generated browser scripts. "
                "No defect-free result is implied."
            ),
        )
