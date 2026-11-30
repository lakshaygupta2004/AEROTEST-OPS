import ast
import copy
import hashlib
import json
import subprocess
from datetime import date,timedelta
from pathlib import Path

import pytest

from agent_platform.services import agent4_live_key6 as live
from agent_platform.services.oneway_source_datasets import oneway_source_datasets
from ui import app as dashboard
from test_prebooking_dashboard_integration import source,write,post,RUN,REVIEWER,PNG,CHECKS,SUFFIXES

KEY1='one_way_mumbai_1: BOM to DEL, departure offset +3 days, 1 adult, 0 children, 0 infants, Economy, no fallback, LOWEST_PRICE. one_way_chennai_2: MAA to BLR, departure offset +5 days, 2 adults, 1 child, 0 infants, Business with Economy fallback, FIRST_AVAILABLE. one_way_hyd_3: HYD to GOI, departure offset +7 days, 1 adult, 0 children, 0 infants, Economy, no fallback, LOWEST_PRICE.'
KEY3='traveller_mix_maa_blr_1: One Way, MAA to BLR, departure offsets +3, +5, +7, +10 days (separate examples); 2 adults, 1 child, 1 infant; expected total 4; Business, Economy fallback; FIRST_AVAILABLE.\ntraveller_mix_maa_blr_2: One Way, MAA to BLR, departure +5 days; 2 adults, 1 child, 0 infants; expected total 3; Business, Economy fallback; FIRST_AVAILABLE.'


def story(key):return {'story_id':key,'source_issue':{'raw_description':KEY1 if key=='KEY-1' else KEY3}}


def test_all_required_examples_parse_without_source_changes():
    for key,expected in [('KEY-1',3),('KEY-3',5)]:
        run=story(key);original=copy.deepcopy(run)
        records=oneway_source_datasets(run)
        assert len(records)==expected and run==original
        assert len({r['example'] for r in records})==expected
        for record in records:
            scope=live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset=record['example'])
            assert scope['passengers']==record['passengers']
            assert scope['departure_offset_days']==record['departure_offset_days']
            assert scope['fare_strategy_source']=='JIRA_DATASET'
            assert scope['return_offset_days'] is None
    first=oneway_source_datasets(story('KEY-1'))
    assert first[1]['passengers']=={'adults':2,'children':1,'infants':0}
    assert first[1]['fare_strategy']=='FIRST_AVAILABLE' and first[1]['fallback_classes']==['Economy']
    third=oneway_source_datasets(story('KEY-3'))
    assert [r['departure_offset_days'] for r in third]==[3,5,7,10,5]
    assert [r['expected_total'] for r in third]==[4,4,4,4,3]


@pytest.mark.parametrize('raw',[
    KEY1.replace('FIRST_AVAILABLE','UNKNOWN'),KEY1+KEY1,
    KEY1.replace('Business with Economy fallback','Business'),
    KEY1.replace('+5 days','+0 days'),
    KEY3.replace('expected total 4','expected total 5'),
    KEY3.replace('+3, +5, +7, +10','+3, +3'),
    KEY3.replace('1 infant','-1 infant'),KEY3.rstrip('.'),
])
def test_incomplete_or_conflicting_datasets_never_guessed(raw):
    key='KEY-1' if raw.startswith('one_way_') else 'KEY-3'
    with pytest.raises(ValueError):oneway_source_datasets({'story_id':key,'source_issue':{'raw_description':raw}})


def test_unknown_and_cross_story_selection_rejected():
    with pytest.raises(ValueError):
        live._approved_prebooking_scope(story('KEY-1'),live._resolve_live_scope(story('KEY-1')),REVIEWER,dataset='traveller_mix_maa_blr_2')
    run=story('KEY-1');run['source_issue']['raw_description']=KEY1.replace('HYD to GOI','XXX to GOI')
    with pytest.raises(ValueError,match='supported airports'):
        live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset='one_way_hyd_3')


@pytest.mark.parametrize('key,example,available,expected',[
 ('KEY-1','one_way_chennai_2',['Business','Economy'],'Business'),
 ('KEY-1','one_way_chennai_2',['Economy'],'Economy'),
 ('KEY-1','one_way_mumbai_1',['Business'],None),
 ('KEY-1','one_way_hyd_3',['Business'],None),
 ('KEY-3','traveller_mix_maa_blr_2',['Business'],'Business'),
 ('KEY-3','traveller_mix_maa_blr_2',['Economy'],'Economy'),
 ('KEY-3','traveller_mix_maa_blr_2',['Premium Economy'],None),
])
def test_generated_cabin_policy_uses_only_supplied_fallback(key,example,available,expected):
    run=story(key);scope=live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER,dataset=example)
    files=live._build_story_live_files(key,f'{key}-TC-001',scope)
    function=next(n for n in ast.parse(files['tests/test_live_irctc.py']).body if isinstance(n,ast.FunctionDef) and n.name=='_choose_cabin_class')
    ns={};exec(compile(ast.fix_missing_locations(ast.Module(body=[function],type_ignores=[])),'cabin_policy','exec'),ns)
    if expected is None:
        with pytest.raises(AssertionError):ns['_choose_cabin_class'](scope['travel_class'],scope['fallback_classes'],available)
    else:assert ns['_choose_cabin_class'](scope['travel_class'],scope['fallback_classes'],available)==expected


EXAMPLES=[(key,item['example']) for key in ('KEY-1','KEY-3') for item in oneway_source_datasets(story(key))]


@pytest.mark.parametrize('key,example',EXAMPLES)
def test_dataset_reaches_quality_gate_ui_and_reports(source,monkeypatch,key,example):
    root,run=source;run.update(story(key));case_id=f'{key}-TC-001'
    run['cases'][0].update(id=case_id,title='Configure traveller counts and travel class' if key=='KEY-3' else 'Submit a valid one-way flight search')
    write(root/'runs'/RUN/'run.json',run)
    calls=[]
    def runner(command,**kwargs):
        calls.append(command)
        if 'compileall' in command or '--collect-only' in command:return subprocess.CompletedProcess(command,0,'','')
        scope=json.loads((Path(kwargs['cwd'])/'live-scope.json').read_text())
        directory=Path(kwargs['env']['AEROTEST_REPORT_DIR']);directory.mkdir(parents=True,exist_ok=True)
        departure=(date.today()+timedelta(days=scope['departure_offset_days'])).isoformat()
        write(directory/'live-browser.json',{'url':f"https://www.air.irctc.co.in/onewaytrip?origin={scope['origin_code']}&destination={scope['destination_code']}&flight_depart_date={departure}",'profile_type':'TEMPORARY_ISOLATED','public_search_submitted':True,'terminal_state':'RESULTS_WITH_FLIGHT_CARDS'})
        write(directory/'live-search-preflight.json',{'status':'PASS','locators':{n:True for n in ('origin','destination','departure_date','trip_type','passengers')},'form':{'trip_type':'One Way','passengers':scope['passengers'],'displayed_total':sum(scope['passengers'].values()),'travel_class':scope['travel_class'],'available_travel_classes':['Economy','Business']},'search_inputs':{'origin_code':scope['origin_code'],'destination_code':scope['destination_code'],'departure_offset_days':scope['departure_offset_days'],'departure_date':departure,'return_date':'','committed_origin_value':f"({scope['origin_code']})",'committed_destination_value':f"({scope['destination_code']})"},'terminal_state':'RESULTS_WITH_FLIGHT_CARDS'})
        (directory/'pytest.html').write_text('<html>fixture</html>')
        (directory/'junit.xml').write_text('<testsuites><testsuite tests="1" failures="0" errors="0" skipped="0"><testcase classname="tests.test_live_irctc" name="test_story_specific_live_public_behavior" /></testsuite></testsuites>')
        journey={'status':'PASS','reviewer':REVIEWER,'evidence_classification':'LIVE','scope':scope,'checks':{n:{'status':'PASS'} for n in CHECKS},'screenshots':{},'credentials_entered':False,'passenger_details_entered':False,'authentication_submitted':False,'booking_submitted':False,'payment_submitted':False}
        for suffix in ('search','results',*SUFFIXES):
            name=f'{case_id}-{suffix}.png';(directory/name).write_bytes(PNG)
            if suffix in SUFFIXES:journey['screenshots'][name]=hashlib.sha256(PNG).hexdigest()
        write(directory/'public-prebooking.json',journey)
        return subprocess.CompletedProcess(command,0,'fixture passed','')
    monkeypatch.setattr(live.subprocess,'run',runner)
    client=dashboard.app.test_client()
    page=client.get(f'/run/{RUN}/automation').data
    assert example.encode() in page
    assert b'name="approve_first_available"' not in page
    response=post(client,prebooking_dataset=example)
    assert response.status_code==302
    saved=json.loads((root/'runs'/RUN/'run.json').read_text())
    assert saved['execution']['public_prebooking']['status']=='PASS'
    assert saved['execution']['public_prebooking']['scope']['source_example']==example
    assert saved['source_issue']==run['source_issue']
    assert len(saved['execution']['results'])==1
    assert saved['report']['status']=='PARTIAL'
    assert example.encode() in client.get(f'/run/{RUN}/reports').data


def test_malformed_named_source_shows_blocker_without_crashing(source):
    root,run=source;run.update(story('KEY-3'))
    run['source_issue']['raw_description']=KEY3.replace('expected total 4','expected total 99')
    write(root/'runs'/RUN/'run.json',run)
    page=dashboard.app.test_client().get(f'/run/{RUN}/automation')
    assert page.status_code==200 and b'Pre-booking source blocker' in page.data
    assert b'Run approved pre-booking checks' not in page.data
