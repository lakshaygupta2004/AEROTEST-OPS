import hashlib
import json
import subprocess
from datetime import date, timedelta
from pathlib import Path
from zipfile import ZipFile

import pytest
from openpyxl import load_workbook

from agent_platform.services import agent4_live_key6 as live
from ui import app as dashboard
from test_prebooking_dashboard_integration import source, write, post, RUN, REVIEWER, PNG

CASE = "KEY-2-TC-002"
SOURCE = "round_del_bom_1: DEL to BOM; departure +3 days; return +6 days; 1 adult, 1 child, 0 infants; Economy with Business fallback; FIRST_AVAILABLE."
CHECKS = ("results_consistency", "onward_itinerary", "return_itinerary", "onward_fares", "return_fares", "login_popup", "popup_close_restores_results")
SUFFIXES = ("results-details", "itinerary-selection", "onward-fares", "fares", "login-popup", "results-restored")


def prepare(source):
    root, run = source
    run['story_id'] = 'KEY-2'
    run['source_issue']['raw_description'] = SOURCE
    run['cases'][0].update(id=CASE, title='Submit a valid round-trip flight search')
    write(root / 'runs' / RUN / 'run.json', run)
    return root, run


def test_source_roundtrip_policy_is_explicit_and_default_search_unchanged():
    run = {'story_id':'KEY-2','source_issue':{'raw_description':SOURCE}}
    default = live._resolve_live_scope(run)
    assert default['passengers']['children'] == 0
    scope = live._approved_prebooking_scope(run,dict(default),REVIEWER)
    assert scope['passengers'] == {'adults':1,'children':1,'infants':0}
    assert scope['travel_class'] == 'Economy' and scope['fallback_classes'] == ['Business']
    assert scope['fare_strategy'] == 'FIRST_AVAILABLE'
    assert scope['return_offset_days'] == 6
    files = live._build_story_live_files('KEY-2',CASE,scope)
    assert 'roundtrip_prebooking.py' in files and 'public_prebooking.py' in files
    for path, content in files.items():
        if path.endswith('.py'):
            compile(content,path,'exec')
    text = files['tests/test_live_irctc.py'].decode()
    assert 'inspect_roundtrip_prebooking as inspect_public_prebooking' in text
    assert '"return_date": search_inputs["return_date"]' in text
    assert '"travel_class": travel_class' in text
    default_files = live._build_story_live_files('KEY-2',CASE,default)
    assert 'roundtrip_prebooking.py' not in default_files


@pytest.mark.parametrize('bad', [
    SOURCE.replace('FIRST_AVAILABLE','LOWEST_PRICE'),
    SOURCE.replace('1 adult, 1 child, 0 infants; ',''),
    SOURCE.replace('Economy with Business fallback','Unspecified'),
    SOURCE.replace('FIRST_AVAILABLE.','')+'\nOther dataset: FIRST_AVAILABLE.',
    SOURCE.replace('1 adult','0 adults'),
])
def test_incomplete_source_never_infers_roundtrip_prebooking(bad):
    run={'story_id':'KEY-2','source_issue':{'raw_description':bad}}
    with pytest.raises(ValueError):
        live._approved_prebooking_scope(run,live._resolve_live_scope(run),REVIEWER)


def fake_roundtrip(monkeypatch, *, outcome='PASS', cabin='Economy', available=None, counts=None):
    calls=[]
    def runner(command, **kwargs):
        calls.append(command)
        if 'compileall' in command or '--collect-only' in command:
            return subprocess.CompletedProcess(command,0,'','')
        directory=Path(kwargs['env']['AEROTEST_REPORT_DIR'])
        directory.mkdir(parents=True,exist_ok=True)
        blocked=outcome.startswith('BLOCKED')
        scope=json.loads((Path(kwargs['cwd'])/'live-scope.json').read_text())
        departure=(date.today()+timedelta(days=scope['departure_offset_days'])).isoformat()
        return_date=(date.today()+timedelta(days=scope['return_offset_days'])).isoformat()
        write(directory/'live-browser.json',{'url':f"https://www.air.irctc.co.in/roundtrip?origin={scope['origin_code']}&destination={scope['destination_code']}&flight_depart_date={departure}&flight_return_date={return_date}", 'profile_type':'TEMPORARY_ISOLATED','public_search_submitted':True,'terminal_state':'RESULTS_WITH_FLIGHT_CARDS'})
        write(directory/'live-search-preflight.json',{
            'status':'PASS','locators':{key:True for key in ('origin','destination','departure_date','return_date','trip_type','passengers')},
            'form':{'trip_type':'Round Trip','passengers':counts or scope['passengers'],'displayed_total':sum(scope['passengers'].values()),'travel_class':cabin,'available_travel_classes':available or ['Economy','Business']},
            'search_inputs':{'origin_code':scope['origin_code'],'destination_code':scope['destination_code'],'departure_offset_days':scope['departure_offset_days'],'departure_date':departure,'return_date':return_date,'committed_origin_value':f"{scope['origin_city']} ({scope['origin_code']})",'committed_destination_value':f"{scope['destination_city']} ({scope['destination_code']})"},
            'terminal_state':'RESULTS_WITH_FLIGHT_CARDS',
        })
        (directory/'pytest.html').write_text('<html>fixture</html>')
        (directory/'junit.xml').write_text(f'<testsuites><testsuite tests="1" failures="0" errors="0" skipped="{int(blocked)}"><testcase classname="tests.test_live_irctc" name="test_story_specific_live_public_behavior">'+('<skipped />' if blocked else '')+'</testcase></testsuite></testsuites>')
        journey={'status':outcome,'evidence_classification':'LIVE','reviewer':REVIEWER,'scope':scope,'checks':{name:{'status':'PASS'} for name in CHECKS},'screenshots':{},'credentials_entered':False,'passenger_details_entered':False,'authentication_submitted':False,'booking_submitted':False,'payment_submitted':False}
        for suffix in ('search','results',*SUFFIXES):
            name=f'{CASE}-{suffix}.png';(directory/name).write_bytes(PNG)
            if suffix not in ('search','results'):
                journey['screenshots'][name]=hashlib.sha256(PNG).hexdigest()
        write(directory/'public-prebooking.json',journey)
        return subprocess.CompletedProcess(command,0,'fixture completed','')
    monkeypatch.setattr(live.subprocess,'run',runner)
    return calls


def test_roundtrip_opt_in_routes_reports_and_packages(source, monkeypatch):
    root, run=prepare(source)
    calls=fake_roundtrip(monkeypatch)
    client=dashboard.app.test_client()
    assert b'KEY-2 round trips' in client.get(f'/run/{RUN}/automation').data
    assert post(client).status_code==302
    result=json.loads((root/'runs'/RUN/'run.json').read_text())
    assert result['execution']['public_prebooking']['evidence_validation_status']=='VERIFIED'
    assert len(result['execution']['results'])==1 and result['report']['status']=='PARTIAL'
    assert 'roundtrip_prebooking.py' in next(c for c in calls if 'compileall' in c)
    assert any('FIRST_AVAILABLE' in action for action in result['agent5_handoff']['allowed_actions'])
    assert not any('LOWEST_PRICE' in action for action in result['agent5_handoff']['allowed_actions'])
    for key in ('live_itinerary_selection_screenshot','live_onward_fares_screenshot','live_fares_screenshot','live_login_popup_screenshot'):
        response=client.get(f'/run/{RUN}/artifact/{key}/view')
        assert response.status_code==200 and response.data==PNG
    with ZipFile(root/result['artifacts']['agent4_live_executable_zip']) as z:
        assert 'roundtrip_prebooking.py' in z.namelist()
        scope=json.loads(z.read('live-scope.json'))
        assert scope['passengers']['children']==1
        assert scope['fare_strategy']=='FIRST_AVAILABLE'
    with ZipFile(root/result['artifacts']['report_pack']) as z:
        pack=json.loads(z.read('REPORT_PACK_MANIFEST.json'))
        for name,meta in pack['files'].items():
            assert hashlib.sha256(z.read(name)).hexdigest()==meta['sha256']
        assert f'run/agent5/live-reports/{CASE}-onward-fares.png' in z.namelist()
        assert f'run/agent5/live-reports/{CASE}-itinerary-selection.png' in z.namelist()
    wb=load_workbook(root/result['artifacts']['agent_workbook'],read_only=True,data_only=True)
    assert any('onward_itinerary' in str(row) for row in wb['Authorized Public Prebooking'].values)
    wb.close()


@pytest.mark.parametrize('cabin,available,valid', [('Business',['Business'],True),('Business',['Economy','Business'],False),('Premium Economy',['Premium Economy'],False)])
def test_only_explicit_fallback_if_preferred_class_unavailable(source,monkeypatch,cabin,available,valid):
    root,_=prepare(source)
    fake_roundtrip(monkeypatch,cabin=cabin,available=available)
    response=post(dashboard.app.test_client())
    assert response.status_code==(302 if valid else 409)
    result=json.loads((root/'runs'/RUN/'run.json').read_text())
    assert result['execution']['status']==('PASSED' if valid else 'FAILED')


def test_roundtrip_wrong_traveller_counts_cannot_pass(source,monkeypatch):
    root,_=prepare(source)
    fake_roundtrip(monkeypatch,counts={'adults':1,'children':0,'infants':0})
    assert post(dashboard.app.test_client()).status_code==409
    assert json.loads((root/'runs'/RUN/'run.json').read_text())['execution']['status']=='FAILED'


def test_unavailable_fare_blocks_without_defect_or_package(source,monkeypatch):
    root,_=prepare(source)
    fake_roundtrip(monkeypatch,outcome='BLOCKED_FARE_UNAVAILABLE')
    response=post(dashboard.app.test_client())
    assert response.status_code==409 and b'fare became unavailable' in response.data
    result=json.loads((root/'runs'/RUN/'run.json').read_text())
    assert result['execution']['status']=='BLOCKED'
    assert not result.get('pending_defects')
    assert 'agent4_live_executable_zip' not in result['artifacts']
