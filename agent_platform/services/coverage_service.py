from __future__ import annotations


class CoverageService:
    def compute(self, story_count: int, requirement_count: int) -> dict:
        return {
            "story_coverage": 100.0 if story_count else 0.0,
            "traceability_completeness": (requirement_count / max(requirement_count, 1)) * 100.0,
        }
