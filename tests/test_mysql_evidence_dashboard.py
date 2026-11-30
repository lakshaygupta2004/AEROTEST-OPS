import hashlib
import json

import pytest

from agent_platform.services import mysql_evidence_verification as mysql
from ui import app as dashboard

RUN = 'RUN-20261130-010101'


@pytest.fixture
def source(tmp_path, monkeypatch):
    screenshot = tmp_path / 'runs' / RUN / 'agent5' / 'login-popup.png'
    screenshot.parent.mkdir(parents=True)
    screenshot.write_bytes(b'verified fixture screenshot')
    run = {'run_id': RUN, 'story_id': 'KEY-6', 'status': 'COMPLETED', 'requirements': [],
           'scenarios': [], 'cases': [], 'automation': {}, 'report': {},
           'execution': {'status': 'PASSED', 'live_execution': True, 'browser': 'Chrome',
                         'results': [{'test_case_id': 'KEY-6-TC-001', 'status': 'PASS'}],
                         'public_prebooking': {'status': 'PASS', 'evidence_validation_status': 'VERIFIED',
                                               'source_scope': {'source_dataset': 'results_bom_del_1'},
                                               'screenshots': {screenshot.name: hashlib.sha256(screenshot.read_bytes()).hexdigest()}}},
           'artifacts': {'live_login_popup_screenshot': screenshot.relative_to(tmp_path).as_posix()}}
    path = tmp_path / 'runs' / RUN / 'run.json'
    path.write_text(json.dumps(run), encoding='utf-8')
    monkeypatch.setattr(dashboard, 'RUNS_ROOT', tmp_path / 'runs')
    monkeypatch.setattr(dashboard, '_refresh_defect_workbook', lambda *args: (tmp_path / 'workbook.xlsx', None))
    calls = []

    def verify(root, **kwargs):
        calls.append((root, kwargs))
        return {'status': 'PASS', 'disposition': 'INSERTED', 'verification_id': 'fixture', 'record': kwargs}

    monkeypatch.setattr(mysql, 'verify_mysql_evidence', verify)
    return path, run, screenshot, calls


def post(client, **overrides):
    with client.session_transaction() as session:
        session['csrf_token'] = 'fixture'
    data = {'csrf_token': 'fixture', 'confirm_mysql': 'yes', 'reviewer': 'Reviewer'}
    data.update(overrides)
    return client.post(f'/run/{RUN}/evidence/mysql', data=data)


def test_verification_persists_separate_evidence_without_changing_results(source):
    path, run, _, calls = source
    response = post(dashboard.app.test_client())
    assert response.status_code == 302
    stored = json.loads(path.read_text())
    assert stored['execution']['results'] == run['execution']['results']
    assert stored['execution']['status'] == 'PASSED'
    assert stored['execution']['mysql_evidence_verification']['status'] == 'PASS'
    assert calls[0][1]['dataset'] == 'results_bom_del_1'
    assert calls[0][1]['authorized'] is True
    report = path.parent.parent.parent / stored['artifacts']['mysql_evidence_verification']
    assert json.loads(report.read_text())['reviewer'] == 'Reviewer'
    client = dashboard.app.test_client()
    for page in ('reports', 'evidence'):
        response = client.get(f'/run/{RUN}/{page}')
        assert response.status_code == 200
        assert b'Isolated MySQL evidence verification' in response.data


@pytest.mark.parametrize('overrides', [{'confirm_mysql': ''}, {'reviewer': ''}, {'reviewer': ' '}, {'reviewer': 'x' * 201}, {'csrf_token': 'invalid'}])
def test_requires_explicit_confirmation_reviewer_and_csrf(source, overrides):
    assert post(dashboard.app.test_client(), **overrides).status_code == 400
    assert not source[3]


@pytest.mark.parametrize('field,value', [('story_id', 'KEY-7'), ('live_execution', False), ('status', 'FAILED'), ('evidence_validation_status', 'UNVERIFIED'), ('source_scope', {})])
def test_rejects_ineligible_evidence(source, field, value):
    path, run, _, calls = source
    target = run if field == 'story_id' else run['execution'] if field in {'live_execution', 'status'} else run['execution']['public_prebooking']
    target[field] = value
    path.write_text(json.dumps(run))
    assert post(dashboard.app.test_client()).status_code == 409
    assert not calls


@pytest.mark.parametrize('tamper', [True, False])
def test_missing_or_changed_screenshot_never_reaches_database(source, tamper):
    _, _, screenshot, calls = source
    if tamper:
        screenshot.write_bytes(b'changed')
    else:
        screenshot.unlink()
    assert post(dashboard.app.test_client()).status_code == 409
    assert not calls


@pytest.mark.parametrize('status', ['BLOCKED', 'FAILED'])
def test_adapter_failure_does_not_change_live_result(source, monkeypatch, status):
    path, run, _, _ = source
    monkeypatch.setattr(mysql, 'verify_mysql_evidence', lambda *args, **kwargs: {'status': status, 'message': 'Sanitized error'})
    assert post(dashboard.app.test_client()).status_code == 302
    stored = json.loads(path.read_text())
    assert stored['execution']['mysql_evidence_verification']['status'] == status
    assert stored['execution']['status'] == 'PASSED'
    assert stored['execution']['results'] == run['execution']['results']


def test_retry_preserves_previous_evidence(source):
    path, _, _, _ = source
    client = dashboard.app.test_client()
    assert post(client).status_code == 302
    assert post(client).status_code == 302
    assert list((path.parent / 'agent6' / 'history').glob('mysql-evidence-*.json'))
