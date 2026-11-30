import ast
import copy
import json

import pytest
from openpyxl import load_workbook

from agent_platform.services import agent4_live_key6 as live
from ui import app as dashboard
from test_prebooking_dashboard_integration import source, write, post, RUN, REVIEWER
from test_roundtrip_dashboard_integration import SOURCE, prepare, fake_roundtrip

SECOND = 'round_maa_hyd_2: MAA to HYD; departure +8 days; return +12 days; 2 adults, 0 children, 0 infants; Economy; no fallback specified.'


def source_run():
    return {'story_id':'KEY-2','source_issue':{'raw_description':SOURCE+'\n'+SECOND}}


@pytest.mark.parametrize('dataset,available,expected', [
    ('round_del_bom_1',['Economy','Business'],'Economy'),
    ('round_del_bom_1',['Business'],'Business'),
    ('round_del_bom_1',['Premium Economy'],None),
    ('round_maa_hyd_2',['Economy','Business'],'Economy'),
    ('round_maa_hyd_2',['Business'],None),
])
def test_generated_cabin_selection_obeys_dataset_policy(dataset,available,expected):
    run=source_run()
    scope=live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset=dataset,approve_first_available=True)
    source=live._build_story_live_files('KEY-2','KEY-2-TC-002',scope)['tests/test_live_irctc.py']
    function=next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='_choose_cabin_class')
    namespace={}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[function],type_ignores=[])),'generated_cabin_policy','exec'),namespace)
    if expected is None:
        with pytest.raises(AssertionError,match='No source-approved cabin class'):
            namespace['_choose_cabin_class'](scope['travel_class'],scope['fallback_classes'],available)
    else:
        assert namespace['_choose_cabin_class'](scope['travel_class'],scope['fallback_classes'],available)==expected


def test_named_dataset_preserves_source_and_separates_human_strategy():
    run=source_run();before=copy.deepcopy(run)
    assert live.key2_prebooking_datasets(run)==['round_del_bom_1','round_maa_hyd_2']
    scope=live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset='round_maa_hyd_2',approve_first_available=True)
    assert run==before
    assert (scope['origin_code'],scope['destination_code'])==('MAA','HYD')
    assert (scope['departure_offset_days'],scope['return_offset_days'])==(8,12)
    assert scope['passengers']=={'adults':2,'children':0,'infants':0}
    assert scope['travel_class']=='Economy' and scope['fallback_classes']==[]
    assert scope['fare_strategy_source']=='HUMAN_APPROVED_TEST_POLICY'
    assert scope['fare_strategy_policy_reviewer']==REVIEWER
    assert scope['source_dataset_text']==SECOND.split(': ',1)[1]
    first=live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset='round_del_bom_1')
    assert first['fare_strategy_source']=='JIRA_DATASET'
    assert first['fallback_classes']==['Business']


@pytest.mark.parametrize('dataset,approved', [('round_maa_hyd_2',False),('unknown',True),('../run',True)])
def test_missing_approval_or_unknown_dataset_is_not_inferred(dataset,approved):
    run=source_run()
    with pytest.raises(ValueError):
        live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset=dataset,approve_first_available=approved)


@pytest.mark.parametrize('second', [
    SECOND.replace('MAA to HYD','XXX to HYD'),
    SECOND.replace('return +12','return +7'),
    SECOND.replace('Economy; no fallback specified','Economy with unknown fallback'),
    SECOND.replace('no fallback specified','LOWEST_PRICE'),
    SECOND+'\n'+SECOND,
])
def test_unapproved_source_variations_and_duplicate_dataset_rejected(second):
    run=source_run();run['source_issue']['raw_description']=SOURCE+'\n'+second
    with pytest.raises(ValueError):
        live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset='round_maa_hyd_2',approve_first_available=True)


def test_second_dataset_must_not_substitute_business_when_economy_is_absent(source,monkeypatch):
    root,run=prepare(source)
    run['source_issue']['raw_description']=SOURCE+'\n'+SECOND
    write(root/'runs'/RUN/'run.json',run)
    fake_roundtrip(monkeypatch,cabin='Business',available=['Business'])
    response=post(dashboard.app.test_client(),prebooking_dataset='round_maa_hyd_2',approve_first_available='yes')
    assert response.status_code==409
    persisted=json.loads((root/'runs'/RUN/'run.json').read_text())
    assert persisted['execution']['status']=='FAILED'
    assert 'agent4_live_executable_zip' not in persisted['artifacts']


def test_missing_policy_is_rejected_by_dashboard_then_approved_and_reported(source,monkeypatch):
    root,run=prepare(source)
    run['source_issue']['raw_description']=SOURCE+'\n'+SECOND
    write(root/'runs'/RUN/'run.json',run)
    original=run['source_issue']['raw_description']
    commands=fake_roundtrip(monkeypatch)
    client=dashboard.app.test_client()
    page=client.get(f'/run/{RUN}/automation').data
    assert b'round_maa_hyd_2' in page and b'name="approve_first_available"' in page
    denied=post(client,prebooking_dataset='round_maa_hyd_2')
    assert denied.status_code==409 and b'Explicitly approve FIRST_AVAILABLE' in denied.data
    assert not commands
    allowed=post(client,prebooking_dataset='round_maa_hyd_2',approve_first_available='yes')
    assert allowed.status_code==302
    persisted=json.loads((root/'runs'/RUN/'run.json').read_text())
    assert persisted['source_issue']['raw_description']==original
    authorization=persisted['public_prebooking_authorization']
    assert authorization['source_dataset']=='round_maa_hyd_2'
    assert authorization['fare_strategy_source']=='HUMAN_APPROVED_TEST_POLICY'
    assert authorization['approved_test_policy']=='FIRST_AVAILABLE'
    assert persisted['execution']['public_prebooking']['scope']['fallback_classes']==[]
    report=client.get(f'/run/{RUN}/reports').data
    assert b'HUMAN_APPROVED_TEST_POLICY' in report and b'None approved' in report
    wb=load_workbook(root/persisted['artifacts']['agent_workbook'],read_only=True,data_only=True)
    rows=list(wb['Authorized Public Prebooking'].values)
    assert any('HUMAN_APPROVED_TEST_POLICY' in str(row) for row in rows)
    wb.close()
