import pytest
from openpyxl import load_workbook

from agent_platform.services import template_workbook
from agent_platform.services.workbook_service import AgentWorkbookService


def test_public_checkout_generates_workbook_without_private_sample(tmp_path, monkeypatch):
    monkeypatch.setattr(template_workbook, 'TEMPLATE', tmp_path / 'missing.xlsx')
    run = {'run_id': 'RUN-20261130-120000', 'story_id': 'DEMO-1', 'mode': 'replay',
           'requirements': [{'id': 'DEMO-1-REQ-001', 'description': 'Example requirement', 'requirement_type': 'AC'}],
           'scenarios': [], 'cases': [{'id': 'DEMO-1-TC-001', 'title': 'Example',
           'steps': [{'action': 'Open example', 'expected_observation': 'Example visible'},
                     {'action': 'Inspect example', 'expected_observation': 'Example unchanged'}]}]}
    path = AgentWorkbookService().generate(run['run_id'], tmp_path / 'runs', run, {'rows': []}, {})
    workbook = load_workbook(path)
    assert workbook.sheetnames[:6] == template_workbook.REFERENCE_SHEETS
    assert 'Generated public layout' in workbook.properties.description
    assert workbook['TEST CASES']['E2'].value == '1. Open example'
    assert workbook['TEST CASES']['E3'].value == '2. Inspect example'
    assert workbook['TEST CASES']['H2'].value == 'Not Executed'
    assert all(workbook['TEST CASES'].cell(3, column).value is None for column in range(1, 5))
    assert workbook['TEST CASES'].data_validations.count == 1
    assert workbook['Test Requirements']['B2'].value == 'DEMO-1-REQ-001'
    assert workbook['DEFECT REPORT'].max_row == 1
    workbook.close()


def test_corrupt_reference_does_not_silently_fall_back(tmp_path, monkeypatch):
    sample = tmp_path / 'corrupt.xlsx'
    sample.write_bytes(b'not the inspected workbook')
    monkeypatch.setattr(template_workbook, 'TEMPLATE', sample)
    with pytest.raises(RuntimeError, match='TEMPLATE_WORKBOOK_UNAVAILABLE'):
        template_workbook.populate_template({}, {})


def test_empty_public_workbook_still_has_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(template_workbook, 'TEMPLATE', tmp_path / 'missing.xlsx')
    workbook = template_workbook.populate_template({}, {'rows': []})
    assert workbook['TEST CASES'].auto_filter.ref == 'A1:J2'
    assert str(workbook['TEST CASES'].data_validations.dataValidation[0].sqref) == 'H2'
    workbook.close()
