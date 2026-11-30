import hashlib
import json

import pytest
from openpyxl import load_workbook

from agent_platform.services.artifact_publication import ArtifactPublicationService
from agent_platform.services.template_workbook import REFERENCE_SHEETS, TEMPLATE
from agent_platform.services.workbook_service import AgentWorkbookService


@pytest.mark.skipif(not TEMPLATE.is_file(), reason="Private reference workbook is intentionally not distributed")
def test_template_workbook_preserves_reference_and_expands_steps(tmp_path):
    template_hash = hashlib.sha256(TEMPLATE.read_bytes()).hexdigest()
    run = {
        "run_id": "RUN-20261118-170101",
        "story_id": "KEY-1",
        "mode": "replay",
        "execution": {"defects": [{"id": "RUN-DEF-1", "summary": "Observed issue", "severity": "Major"}]},
        "cases": [{
            "id": "KEY-1-TC-001", "scenario_id": "KEY-1-TS-001",
            "title": "Search", "prerequisites": ["Browser ready"],
            "test_data": {"source": "BOM"},
            "steps": [
                {"action": "Open", "expected_observation": "Open"},
                {"action": "Search", "expected_observation": "Results"},
            ],
        }],
    }
    path = AgentWorkbookService().generate(run["run_id"], tmp_path, run, {"rows": []}, {})
    output = load_workbook(path)
    sample = load_workbook(TEMPLATE)
    assert output.sheetnames[:6] == REFERENCE_SHEETS
    assert output.sheetnames[6:]
    for name in REFERENCE_SHEETS:
        actual_sheet, template_sheet = output[name], sample[name]
        assert actual_sheet.sheet_view.showGridLines == template_sheet.sheet_view.showGridLines
        assert actual_sheet.freeze_panes == template_sheet.freeze_panes
        assert [c.value for c in actual_sheet[1]] == [c.value for c in template_sheet[1]]
        assert {
            key: value.width
            for key, value in actual_sheet.column_dimensions.items()
            if value.width is not None
        } == {
            key: value.width
            for key, value in template_sheet.column_dimensions.items()
            if value.width is not None
        }
        assert list(actual_sheet.tables) == list(template_sheet.tables)
        for table_name in template_sheet.tables:
            actual_table = actual_sheet.tables[table_name]
            template_table = template_sheet.tables[table_name]
            actual_style = actual_table.tableStyleInfo
            template_style = template_table.tableStyleInfo
            assert (
                actual_style.name,
                actual_style.showFirstColumn,
                actual_style.showLastColumn,
                actual_style.showRowStripes,
                actual_style.showColumnStripes,
            ) == (
                template_style.name,
                template_style.showFirstColumn,
                template_style.showLastColumn,
                template_style.showRowStripes,
                template_style.showColumnStripes,
            )
        if name == "Index":
            for row in range(1, template_sheet.max_row + 1):
                for column in range(1, template_sheet.max_column + 1):
                    assert actual_sheet.cell(row, column)._style == template_sheet.cell(row, column)._style
        elif name == "TEST CASES":
            first_step_styles = [template_sheet.cell(2, column)._style for column in range(1, 11)]
            continuation_styles = [template_sheet.cell(3, column)._style for column in range(1, 11)]
            for row in range(2, actual_sheet.max_row + 1):
                expected_styles = (
                    first_step_styles if actual_sheet.cell(row, 2).value else continuation_styles
                )
                for column, expected_style in enumerate(expected_styles, 1):
                    assert actual_sheet.cell(row, column)._style == expected_style
            template_rules = [
                (rule.type, rule.operator, tuple(rule.formula or []))
                for rules in template_sheet.conditional_formatting._cf_rules.values()
                for rule in rules
            ]
            actual_rules = [
                (rule.type, rule.operator, tuple(rule.formula or []))
                for rules in actual_sheet.conditional_formatting._cf_rules.values()
                for rule in rules
            ]
            assert all(rule in actual_rules for rule in template_rules)
        else:
            row_patterns = [
                [template_sheet.cell(row, column)._style for column in range(1, template_sheet.max_column + 1)]
                for row in (2, 3)
            ]
            for row in range(2, actual_sheet.max_row + 1):
                for column, expected_style in enumerate(row_patterns[(row - 2) % 2], 1):
                    assert actual_sheet.cell(row, column)._style == expected_style
    sheet = output["TEST CASES"]
    assert sheet["E2"].value == "1. Open"
    assert sheet["E3"].value == "2. Search"
    assert sheet.row_dimensions[2].height == sample["TEST CASES"].row_dimensions[2].height
    assert sheet.row_dimensions[3].height == sample["TEST CASES"].row_dimensions[3].height
    assert all(sheet.cell(3, col).value is None for col in range(1, 5))
    assert "BOM" in sheet["J2"].value
    assert sheet["H2"].value == "Not Executed"
    assert sheet["B2"].style_id == sample["TEST CASES"]["B2"].style_id
    assert sheet["J2"].style_id == sample["TEST CASES"]["J2"].style_id
    assert sheet.data_validations.count == 1
    assert len(next(iter(sheet.conditional_formatting._cf_rules.values()))) == 5
    assert output["DEFECT REPORT"]["B2"].value == "RUN-DEF-1"
    assert output["DEFECT REPORT"]["C2"].value == "Observed issue"
    assert output["DEFECT REPORT"].max_row == 2
    assert "DF001" not in [cell.value for row in output["DEFECT REPORT"] for cell in row]
    assert hashlib.sha256(TEMPLATE.read_bytes()).hexdigest() == template_hash
    output.close()
    sample.close()
    empty_run = {**run, "run_id": "RUN-20261118-170103", "execution": {"defects": []}}
    empty_path = AgentWorkbookService().generate(empty_run["run_id"], tmp_path, empty_run, {"rows": []}, {})
    empty_workbook = load_workbook(empty_path)
    assert all(empty_workbook["DEFECT REPORT"].cell(row, 2).value is None
               for row in range(2, empty_workbook["DEFECT REPORT"].max_row + 1))
    empty_workbook.close()


def test_publication_verifies_files_and_rejects_unsafe_paths(tmp_path):
    run_id = "RUN-20261118-170101"
    directory = tmp_path / "runs" / run_id
    directory.mkdir(parents=True)
    keys = [key for group in ArtifactPublicationService.GROUPS.values() for key in group]
    artifacts = {}
    for key in keys:
        source = directory / f"{key}.txt"
        source.write_text(key, encoding="utf-8")
        artifacts[key] = str(source.relative_to(tmp_path))
    run = {"run_id": run_id, "story_id": "KEY-1", "status": "COMPLETED",
           "execution": {"evidence_classification": "REPLAY"}, "artifacts": artifacts}
    report = ArtifactPublicationService().publish(run_id, tmp_path, run)
    assert report.status == "PUBLICATION_COMPLETED"
    for item in report.files:
        source = tmp_path / item.source_run_path
        target = tmp_path / item.published_path
        assert hashlib.sha256(source.read_bytes()).hexdigest() == item.sha256
        assert hashlib.sha256(target.read_bytes()).hexdigest() == item.sha256
    for name in ("evidence", "logs", "outputs"):
        assert json.loads((tmp_path / name / "index.json").read_text())
        root = tmp_path / name / run_id
        manifest = json.loads((root / "checksums.json").read_text())
        assert manifest
        assert len(json.loads((root / "index.json").read_text())) == len(manifest)
        for item in manifest:
            target = root / item["relative_path"]
            source = tmp_path / item["source_path"]
            assert item["size_bytes"] == target.stat().st_size
            assert hashlib.sha256(target.read_bytes()).hexdigest() == item["sha256"]
            assert hashlib.sha256(source.read_bytes()).hexdigest() == item["sha256"]
            assert item["classification"] == "REPLAY"
            assert item["generated_at"]
    before = {
        name: (tmp_path / name / run_id / "checksums.json").read_bytes()
        for name in ("evidence", "logs", "outputs")
    }
    ArtifactPublicationService().publish(run_id, tmp_path, run)
    assert before == {
        name: (tmp_path / name / run_id / "checksums.json").read_bytes()
        for name in ("evidence", "logs", "outputs")
    }
    run["execution"] = {"execution_mode": "LIVE", "live_execution": True}
    mixed_publication = ArtifactPublicationService().publish(run_id, tmp_path, run)
    assert mixed_publication.status == "PUBLICATION_COMPLETED_WITH_WARNINGS"
    assert any("unchanged REPLAY artifact retained" in warning for warning in mixed_publication.warnings)
    for group in ("evidence", "logs", "outputs"):
        manifest = json.loads(
            (tmp_path / group / run_id / "checksums.json").read_text(encoding="utf-8")
        )
        assert all(item["classification"] == "REPLAY" for item in manifest)
    run["execution"] = {"execution_mode": "REPLAY_BROWSER_MOCK", "evidence_classification": "LIVE"}
    with pytest.raises(ValueError, match="Replay execution cannot be published as live"):
        ArtifactPublicationService().publish(run_id, tmp_path, run)
    run["execution"] = {"evidence_classification": "REPLAY"}
    run["artifacts"]["pytest_html"] = "../outside.txt"
    with pytest.raises(ValueError, match="outside the run root"):
        ArtifactPublicationService().publish(run_id, tmp_path, run)


def test_publication_derives_live_classification_from_verified_execution_mode(tmp_path):
    run_id = "RUN-20261118-170102"
    directory = tmp_path / "runs" / run_id
    directory.mkdir(parents=True)
    artifacts = {}
    for keys in ArtifactPublicationService.GROUPS.values():
        for key in keys:
            source = directory / f"{key}.txt"
            source.write_text(key, encoding="utf-8")
            artifacts[key] = str(source.relative_to(tmp_path))
    run = {"run_id": run_id, "story_id": "KEY-1", "status": "COMPLETED",
           "execution": {"execution_mode": "LIVE", "live_execution": True}, "artifacts": artifacts}
    report = ArtifactPublicationService().publish(run_id, tmp_path, run)
    assert all(item.classification == "LIVE" for item in report.files)
