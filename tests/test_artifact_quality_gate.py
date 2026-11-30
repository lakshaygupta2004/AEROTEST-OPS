import json

import pytest

from agent_platform.mcp_servers.artifact_mcp_server import run_quality_gate


@pytest.mark.parametrize(
    ("findings", "status"),
    [
        ([], "PASS"),
        ([{"severity": "MAJOR", "code": "A4-MAJ-001"}] * 2, "PASS"),
        ([{"severity": "MAJOR", "code": "A4-MAJ-001"}] * 3, "NEEDS_REWORK"),
        ([{"severity": "CRITICAL", "code": "A4-CRIT-003"}], "BLOCK"),
    ],
)
def test_quality_gate_uses_finding_severity(findings, status):
    result = json.loads(run_quality_gate("RUN-20261118-110001", "agent4", json.dumps(findings)))
    assert result["status"] == "NOT_ASSESSED"
    assert result["provisional_decision"] == status
    assert result["findings"] == findings


@pytest.mark.parametrize("findings", ['{}', '[{"severity":"UNKNOWN","code":"X"}]', '[{}]', '[1]'])
def test_quality_gate_rejects_invalid_findings(findings):
    with pytest.raises(ValueError):
        run_quality_gate("RUN-20261118-110001", "agent4", findings)
