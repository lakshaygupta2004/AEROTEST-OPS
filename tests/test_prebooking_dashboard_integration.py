import ast
import base64
import hashlib
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from agent_platform.services import agent4_live_key6 as live
from ui import app as dashboard
from test_agent4_live_key6 import _ready_search_case, _write_live_artifacts

RUN = "RUN-20261126-170501"
CASE = "KEY-7-TC-001"
REVIEWER = "Approved reviewer"
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jm6kAAAAASUVORK5CYII=")
CHECKS = ("results_consistency", "flight_details", "price_sort", "airline_filter", "stops_filter", "departure_filter", "arrival_filter", "price_filter", "flight_selection", "fare_cards", "fare_context", "login_popup", "popup_close_restores_results")
SUFFIXES = ("results-details", "airline-filter", "price-filter", "fares", "login-popup", "results-restored")


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def source(tmp_path, monkeypatch):
    run = {"run_id": RUN, "story_id": "KEY-7", "created_at": "2026-11-26T17:05:01+05:30",
           "mode": "replay", "status": "AUTOMATION_PLAN_PENDING", "requirements": [], "scenarios": [],
           "source_issue": {"raw_description": "BOM to DEL, departure offset +3 days, 1 adult, Economy, LOWEST_PRICE."},
           "automation": {}, "execution": {}, "report": {}, "artifacts": {}, "cases": [_ready_search_case()]}
    write(tmp_path / "runs" / RUN / "run.json", run)
    monkeypatch.setattr(dashboard, "RUNS_ROOT", tmp_path / "runs")
    for flag in ("LIVE_IRCTC_ENABLED", "LIVE_SEARCH_ENABLED", "LIVE_LOGIN_POPUP_ENABLED"):
        monkeypatch.setattr(dashboard, flag, True)
    for flag in ("LIVE_BOOKING_ENABLED", "LIVE_PAYMENT_ENABLED", "LIVE_CANCELLATION_ENABLED", "LIVE_REFUND_ENABLED"):
        monkeypatch.setattr(dashboard, flag, False)
    return tmp_path, run


def fake_browser(monkeypatch, *, outcome="PASS", tamper=False):
    commands = []

    def fake_run(command, **kwargs):
        commands.append(command)
        if "compileall" in command or "--collect-only" in command:
            return subprocess.CompletedProcess(command, 0, "", "")
        directory = Path(kwargs["env"]["AEROTEST_REPORT_DIR"])
        blocked = outcome in {"BLOCKED_NO_INVENTORY", "BLOCKED_SEARCH_ERROR"}
        failed = outcome == "FAILED"
        _write_live_artifacts(directory, passed=not failed, test_case_id=CASE,
                              terminal_state="SEARCH_ERROR" if outcome == "BLOCKED_SEARCH_ERROR" else "NO_FLIGHTS" if blocked else "RESULTS_WITH_FLIGHT_CARDS")
        preflight_path = directory / 'live-search-preflight.json'
        preflight = json.loads(preflight_path.read_text())
        preflight['form']['displayed_total'] = 1
        preflight['search_inputs'].update(committed_origin_value='Mumbai (BOM)', committed_destination_value='New Delhi (DEL)')
        write(preflight_path, preflight)
        xml_child = '<skipped message="No inventory" />' if blocked else '<failure message="UI failure" />' if failed else ''
        (directory / "junit.xml").write_text(
            f'<testsuites><testsuite tests="1" failures="{int(failed)}" errors="0" skipped="{int(blocked)}"><testcase classname="tests.test_live_irctc" name="test_story_specific_live_public_behavior">{xml_child}</testcase></testsuite></testsuites>'
        )
        journey = {"status": outcome, "evidence_classification": "LIVE", "reviewer": REVIEWER,
                   "scope": "Public inspection only", "checks": {} if blocked else {name: {"status": "PASS"} for name in CHECKS},
                   "screenshots": {}, "credentials_entered": False, "authentication_submitted": False,
                   "passenger_details_entered": False, "booking_submitted": False, "payment_submitted": False}
        scope = json.loads((Path(kwargs['cwd']) / 'live-scope.json').read_text())
        if not blocked:
            if scope.get('verify_fare_retention'):
                journey['checks']['fare_retention'] = {'status': 'PASS'}
            for suffix in (*SUFFIXES, *(['fare-retention'] if scope.get('verify_fare_retention') else [])):
                filename = f"{CASE}-{suffix}.png"
                (directory / filename).write_bytes(PNG)
                journey["screenshots"][filename] = hashlib.sha256(PNG).hexdigest()
            if tamper:
                journey["screenshots"][f"{CASE}-login-popup.png"] = "0" * 64
        if failed:
            journey["error"] = "Popup failed to close"
            (directory / f"{CASE}-prebooking-failure.png").write_bytes(PNG)
        write(directory / "public-prebooking.json", journey)
        return subprocess.CompletedProcess(command, 1 if failed else 0, "fixture execution", "")

    monkeypatch.setattr(live.subprocess, "run", fake_run)
    return commands


def post(client, suffix="prebooking", **overrides):
    with client.session_transaction() as session:
        session["csrf_token"] = "test-csrf"
    values = {"csrf_token": "test-csrf", "confirm_prebooking": "yes", "reviewer": REVIEWER}
    values.update(overrides)
    return client.post(f"/run/{RUN}/automation/{suffix}", data=values)


def test_generated_project_preserves_default_and_requires_opt_in():
    run = {"story_id": "KEY-7", "source_issue": {"raw_description": "BOM to DEL, departure offset +3 days."}}
    scope = live._resolve_live_scope(run)
    default = live._build_story_live_files("KEY-7", CASE, scope)
    assert "public_prebooking.py" not in default
    approved = live._build_story_live_files("KEY-7", CASE, {**scope, "prebooking_authorized": True,
                    "prebooking_reviewer": REVIEWER, "fare_strategy": "LOWEST_PRICE"})
    assert "public_prebooking.py" in approved
    for name, data in approved.items():
        if name.endswith(".py"):
            compile(data, name, "exec")
    assert b'inspect_public_prebooking' in approved['tests/test_live_irctc.py']
    with pytest.raises(ValueError, match="reviewed one-way"):
        live._build_story_live_files("KEY-7", CASE, {**scope, "prebooking_authorized": True})


@pytest.mark.parametrize('state', ['stable','recoverable','unrecoverable'])
def test_generated_search_rechecks_current_airport_values_before_submission(state):
    scope = {'origin_city':'Mumbai','origin_code':'BOM','destination_city':'New Delhi','destination_code':'DEL'}
    source = live._build_story_live_files('KEY-7',CASE,scope)['tests/test_live_irctc.py']
    function = next(node for node in ast.parse(source).body if isinstance(node,ast.FunctionDef) and node.name=='_ensure_route_committed')
    values = {'stationFrom':'Mumbai (BOM)' if state=='stable' else '', 'stationTo':'New Delhi (DEL)'}
    calls=[]
    def select(driver,wait,field_id,city,code):
        calls.append(field_id)
        if state=='unrecoverable':
            return {'selected':False}
        values[field_id]=f'{city} ({code})'
        return {'selected':True}
    driver=SimpleNamespace(find_element=lambda by,field_id:SimpleNamespace(get_attribute=lambda name:values[field_id]))
    namespace={'SCOPE':scope,'By':SimpleNamespace(ID='id'),'_select_city':select}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function],type_ignores=[])),'generated_route_guard','exec'),namespace)
    if state=='unrecoverable':
        with pytest.raises(AssertionError,match='could not be committed'):
            namespace['_ensure_route_committed'](driver,None)
    else:
        assert namespace['_ensure_route_committed'](driver,None)=={'origin':'Mumbai (BOM)','destination':'New Delhi (DEL)'}
        assert calls==([] if state=='stable' else ['stationFrom'])


@pytest.mark.parametrize('terminal,expected', [('SEARCH_ERROR','BLOCKED_SEARCH_ERROR'),('NO_FLIGHTS','BLOCKED_NO_INVENTORY')])
def test_generated_dependency_guard_skips_before_prebooking_inspector(tmp_path, terminal, expected):
    scope = {'trip_type':'One Way','prebooking_authorized':True,'prebooking_reviewer':REVIEWER,'fare_strategy':'LOWEST_PRICE'}
    source = live._build_story_live_files('KEY-7',CASE,scope)['tests/test_live_irctc.py']
    tree = ast.parse(source)
    function = next(node for node in tree.body if isinstance(node,ast.FunctionDef) and node.name=='test_story_specific_live_public_behavior')
    guard = next(node for node in function.body if isinstance(node,ast.If) and ast.unparse(node.test)=="preflight['terminal_state'] != 'RESULTS_WITH_FLIGHT_CARDS'")
    inspector_import = next(node for node in function.body if isinstance(node,ast.ImportFrom) and node.module=='public_prebooking')
    assert function.body.index(guard) < function.body.index(inspector_import)
    module = ast.fix_missing_locations(ast.Module(body=[guard],type_ignores=[]))
    with pytest.raises(pytest.skip.Exception):
        exec(compile(module,'generated_prebooking_guard','exec'),{'preflight':{'terminal_state':terminal},'report_dir':tmp_path,'SCOPE':scope,'json':json,'pytest':pytest})
    report = json.loads((tmp_path/'public-prebooking.json').read_text())
    assert report['status']==expected and report['checks']=={}
    assert report['authentication_submitted'] is False


@pytest.mark.parametrize("values", [{"reviewer": ""}, {"confirm_prebooking": ""}, {"reviewer": "x" * 201}])
def test_missing_or_invalid_authorization_never_starts_browser(source, monkeypatch, values):
    root, _ = source
    calls = fake_browser(monkeypatch)
    response = post(dashboard.app.test_client(), **values)
    assert response.status_code == 409
    assert calls == []
    assert not (root / "runs" / RUN / "agent4/python-working-copy-live").exists()


@pytest.mark.parametrize("flag", ["LIVE_LOGIN_POPUP_ENABLED", "LIVE_SEARCH_ENABLED", "LIVE_BOOKING_ENABLED", "LIVE_PAYMENT_ENABLED", "LIVE_CANCELLATION_ENABLED", "LIVE_REFUND_ENABLED"])
def test_disabled_or_unsafe_policy_prevents_opt_in(source, monkeypatch, flag):
    calls = fake_browser(monkeypatch)
    monkeypatch.setattr(dashboard, flag, flag not in {"LIVE_LOGIN_POPUP_ENABLED", "LIVE_SEARCH_ENABLED"})
    assert post(dashboard.app.test_client()).status_code == 409
    assert calls == []


def test_prebooking_post_requires_csrf(source, monkeypatch):
    calls = fake_browser(monkeypatch)
    response = dashboard.app.test_client().post(f'/run/{RUN}/automation/prebooking', data={'confirm_prebooking':'yes','reviewer':REVIEWER})
    assert response.status_code == 400 and calls == []


@pytest.mark.parametrize('story', ['KEY-4','KEY-5'])
def test_unsupported_prebooking_stories_do_not_launch(source, monkeypatch, story):
    root, run = source
    run['story_id'] = story
    write(root / 'runs' / RUN / 'run.json', run)
    calls = fake_browser(monkeypatch)
    response = post(dashboard.app.test_client())
    assert response.status_code == 409 and b'one-way KEY-1' in response.data
    assert calls == []


def test_key7_uses_explicit_acceptance_criterion_strategy_and_requests_retention():
    run={'story_id':'KEY-7','source_issue':{'raw_description':'BOM to DEL one-way; departure offset +3 days.', 'acceptance_criteria':['Select a currently displayed flight and its lowest available fare dynamically; verify the fare belongs to that flight.']}}
    scope=live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER)
    assert scope['fare_strategy']=='LOWEST_PRICE'
    assert scope['fare_strategy_source']=='JIRA_ACCEPTANCE_CRITERION'
    assert scope['verify_fare_retention'] is True
    run['source_issue']['acceptance_criteria']=[]
    with pytest.raises(ValueError,match='LOWEST_PRICE'):
        live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER)


def test_source_fare_strategy_is_required_before_execution(source, monkeypatch):
    root, run = source
    run['source_issue']['raw_description'] = 'BOM to DEL, departure offset +3 days, FIRST_AVAILABLE.'
    write(root / 'runs' / RUN / 'run.json', run)
    calls = fake_browser(monkeypatch)
    response = post(dashboard.app.test_client())
    assert response.status_code == 409 and b'LOWEST_PRICE' in response.data
    assert calls == []


def test_default_search_route_does_not_opt_into_prebooking(source, monkeypatch):
    calls = []
    def runner(*args, **kwargs):
        calls.append((args, kwargs))
    monkeypatch.setattr(dashboard, 'run_live_irctc_key6', runner)
    assert post(dashboard.app.test_client(), suffix='live').status_code == 302
    assert calls[0][1] == {}


def test_concurrent_live_request_does_not_launch_or_release_another_lock(source, monkeypatch):
    calls = fake_browser(monkeypatch)
    assert dashboard._LIVE_RUN_LOCK.acquire(blocking=False)
    try:
        response = post(dashboard.app.test_client())
        assert response.status_code == 409 and b'already running' in response.data
        assert dashboard._LIVE_RUN_LOCK.locked()
        assert calls == []
    finally:
        dashboard._LIVE_RUN_LOCK.release()


def test_approved_flow_publishes_screenshots_checks_and_preserves_counts(source, monkeypatch):
    root, _ = source
    calls = fake_browser(monkeypatch)
    client = dashboard.app.test_client()
    before = client.get(f'/run/{RUN}/automation').data
    assert b'Run approved pre-booking checks' in before
    assert post(client).status_code == 302
    run = json.loads((root / 'runs' / RUN / 'run.json').read_text())
    assert run['execution']['public_prebooking']['status'] == 'PASS'
    assert run['execution']['execution_count'] == 1 and len(run['execution']['results']) == 1
    assert run['report']['status'] == 'PARTIAL'
    assert run['public_prebooking_authorization']['reviewer'] == REVIEWER
    assert 'authentication' in run['agent5_handoff']['forbidden_actions']
    assert any('public_prebooking.py' in command for command in calls if 'compileall' in command)
    artifacts = run['artifacts']
    manifest = json.loads((root / artifacts['evidence_manifest']).read_text())
    for relative, sha in manifest['files'].items():
        assert hashlib.sha256((root / 'runs' / RUN / relative).read_bytes()).hexdigest() == sha
    for stage in ('automation','execution','evidence','reports'):
        page = client.get(f'/run/{RUN}/{stage}')
        assert page.status_code == 200
        assert b'Authorized public pre-booking evidence' in page.data
        assert b'Login popup' in page.data
    image = client.get(f'/run/{RUN}/artifact/live_login_popup_screenshot/view')
    assert image.status_code == 200 and image.mimetype == 'image/png' and image.data == PNG
    assert client.get(f'/run/{RUN}/artifact/live_prebooking_failure_screenshot/view').status_code == 404
    with ZipFile(root / artifacts['report_pack']) as pack:
        assert f'run/agent5/live-reports/{CASE}-login-popup.png' in pack.namelist()
        assert 'run/agent5/live-reports/public-prebooking.json' in pack.namelist()
    workbook = load_workbook(root / artifacts['agent_workbook'],read_only=True,data_only=True)
    assert 'Authorized Public Prebooking' in workbook.sheetnames
    workbook.close()
    count = len(calls)
    assert post(client).status_code == 409
    assert len(calls) == count


@pytest.mark.parametrize('outcome', ['FAILED','BLOCKED_NO_INVENTORY','BLOCKED_SEARCH_ERROR'])
def test_failed_or_blocked_attempt_keeps_evidence_without_false_pass(source, monkeypatch, outcome):
    root, _ = source
    fake_browser(monkeypatch, outcome=outcome)
    client = dashboard.app.test_client()
    response = post(client)
    assert response.status_code == 409
    run = json.loads((root / 'runs' / RUN / 'run.json').read_text())
    assert run['execution']['public_prebooking']['status'] == outcome
    assert 'agent4_live_executable_zip' not in run['artifacts']
    assert client.get(f'/run/{RUN}/artifact/public_prebooking_report').status_code == 200
    if outcome.startswith('BLOCKED'):
        assert run['execution']['status'] == 'BLOCKED'
        assert not run.get('pending_defects')
        assert (b'public search returned an error' if outcome == 'BLOCKED_SEARCH_ERROR' else b'no rendered flight inventory') in response.data
        assert client.get(f'/run/{RUN}/artifact/live_search_screenshot/view').status_code == 200
    else:
        assert run['execution']['status'] == 'FAILED'
        assert len(run['pending_defects']) == 1
        assert run['pending_defects'][0]['stage'] == 'Agent 4 Public Prebooking'
        assert run['artifacts']['public_prebooking_report'] in run['pending_defects'][0]['evidence']
        assert client.get(f'/run/{RUN}/artifact/live_prebooking_failure_screenshot/view').status_code == 200


def test_tampered_popup_screenshot_is_not_packaged_as_pass(source, monkeypatch):
    root, _ = source
    fake_browser(monkeypatch, tamper=True)
    assert post(dashboard.app.test_client()).status_code == 409
    run = json.loads((root / 'runs' / RUN / 'run.json').read_text())
    assert run['execution']['status'] == 'FAILED'
    assert 'agent4_live_executable_zip' not in run['artifacts']
