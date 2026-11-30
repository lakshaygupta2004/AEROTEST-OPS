from __future__ import annotations

from dataclasses import dataclass


@dataclass
class ReportBundle:
    story_id: str
    status: str
    summary: str


class ReportAgent:
    def run(self, story_id: str, source: dict) -> ReportBundle:
        return ReportBundle(
            story_id=story_id,
            status="PARTIAL",
            summary=f"Story {story_id} produced a partial, replay-safe report bundle.",
        )
