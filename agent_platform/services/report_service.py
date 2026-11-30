from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class ReportService:
    def __init__(self, root: str | Path):
        self.root = Path(root)

    def generate(self, run_id: str, payload: dict) -> Path:
        out_dir = self.root / run_id / "reports"
        out_dir.mkdir(parents=True, exist_ok=True)
        report_path = out_dir / "executive-summary.json"
        report: dict[str, Any] = {
            "run_id": run_id,
            "story_id": payload["story_id"],
            "mode": payload.get("mode", "replay"),
            "status": payload["status"],
            "created_at": payload["created_at"],
            "execution_status": payload["execution"]["status"],
            "summary": {
                "requirement_count": len(payload.get("requirements", [])),
                "scenario_count": len(payload.get("scenarios", [])),
                "test_case_count": len(payload.get("cases", [])),
            },
            "safety_boundary": "Replay only; no live IRCTC booking, payment, or login execution.",
        }
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report_path
