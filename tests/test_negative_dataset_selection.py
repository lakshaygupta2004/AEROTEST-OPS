import copy
import json
import subprocess

import pytest

from agent_platform.services import agent4_live_key6 as live
from ui import app as dashboard
from test_prebooking_dashboard_integration import source, write, post, RUN

KEY4='Run each as an independent example: BOM to BOM (identical_route_bom), MAA to MAA (identical_route_maa), and HYD to HYD (identical_route_hyd).'
KEY5='date_validation_hyd_goi: HYD to GOI; departure +10 days; invalid return +7 days; same-day boundary +10 days.\ndate_validation_maa_bom: MAA to BOM; departure +12 days; invalid return +9 days; same-day boundary +12 days.'


def story(key):
    return {'story_id':key,'source_issue':{'raw_description':KEY4 if key=='KEY-4' else KEY5}}


@pytest.mark.parametrize('dataset,code',[('identical_route_bom','BOM'),('identical_route_maa','MAA'),('identical_route_hyd','HYD')])
def test_identical_pairs_are_selected_only_from_source(dataset,code):
    run=story('KEY-4');before=copy.deepcopy(run)
    selected=live._selected_negative_scope(run,live._resolve_live_scope(run),dataset)
    assert selected['origin_code']==selected['destination_code']==code
    assert selected['capability']=='IDENTICAL_ROUTE_VALIDATION'
    assert 'safe relative-date setup' in selected['date_policy']
    assert run==before


@pytest.mark.parametrize('dataset,route,departure,invalid,same',[
    ('date_validation_hyd_goi',('HYD','GOI'),10,7,10),
    ('date_validation_maa_bom',('MAA','BOM'),12,9,12),
])
def test_date_examples_preserve_invalid_and_discovery_offsets(dataset,route,departure,invalid,same):
    run=story('KEY-5');before=copy.deepcopy(run)
    selected=live._selected_negative_scope(run,live._resolve_live_scope(run),dataset)
    assert (selected['origin_code'],selected['destination_code'])==route
    assert selected['departure_offset_days']==departure
    assert selected['return_offset_days']==invalid
    assert selected['same_day_offset_days']==same
    assert selected['capability']=='EARLIER_RETURN_DATE_VALIDATION'
    assert run==before
    generated=live._build_story_live_files('KEY-5','KEY-5-TC-020',selected)
    assert b'options.page_load_strategy = "eager"' in generated['conftest.py']
    assert b'wait.until(EC.presence_of_element_located(locator))' in generated['tests/test_live_irctc.py']
    for name,data in generated.items():
        if name.endswith('.py'):compile(data,name,'exec')


@pytest.mark.parametrize('key,dataset',[('KEY-4','../arbitrary'),('KEY-4','date_validation_hyd_goi'),('KEY-5','identical_route_bom')])
def test_unknown_or_cross_story_dataset_is_rejected(key,dataset):
    run=story(key)
    with pytest.raises(ValueError,match='unambiguous'):
        live._selected_negative_scope(run,live._resolve_live_scope(run),dataset)


@pytest.mark.parametrize('change',[
    lambda s:s+'\n'+s,
    lambda s:s.replace('MAA to BOM','XXX to BOM'),
    lambda s:s.replace('invalid return +9','invalid return +13'),
    lambda s:s.replace('same-day boundary +12','same-day boundary +11'),
])
def test_invalid_or_ambiguous_source_is_not_executed(change):
    run=story('KEY-5');run['source_issue']['raw_description']=change(KEY5)
    with pytest.raises(ValueError):
        live._selected_negative_scope(run,live._resolve_live_scope(run),'date_validation_maa_bom')


def test_negative_dataset_requires_confirmation_and_keeps_existing_default(source,monkeypatch):
    root,run=source;run['story_id']='KEY-4';run['source_issue']['raw_description']=KEY4
    write(root/'runs'/RUN/'run.json',run)
    calls=[]
    monkeypatch.setattr(dashboard,'run_live_irctc_key6',lambda *a,**kw:calls.append(kw))
    client=dashboard.app.test_client()
    page=client.get(f'/run/{RUN}/automation').data
    assert b'identical_route_maa' in page and b'confirm_negative' in page
    response=post(client,suffix='live',negative_dataset='identical_route_maa')
    assert response.status_code==409 and calls==[]
    assert post(client,suffix='live',negative_dataset='identical_route_maa',confirm_negative='yes').status_code==302
    assert calls==[{'negative_dataset':'identical_route_maa'}]
    assert post(client,suffix='live').status_code==302
    assert calls[-1]=={}


def test_selected_dataset_reaches_generated_scope_without_source_mutation(source,monkeypatch):
    root,run=source;run.update(story_id='KEY-5')
    run['source_issue']['raw_description']=KEY5
    run['cases'][0].update(id='KEY-5-TC-020',title='Reject a return date earlier than departure')
    write(root/'runs'/RUN/'run.json',run)
    monkeypatch.setattr(live.subprocess,'run',lambda command,**kw:subprocess.CompletedProcess(command,0,'',''))
    scopes=[]
    def validation(**kw):
        scopes.append(kw['expected_scope'])
        return {'status':'FAIL','browser':{},'exit_code':1},{}
    monkeypatch.setattr(live,'_run_agent4_live_validation',validation)
    with pytest.raises(RuntimeError,match='no package'):
        live.run_live_irctc_key6(RUN,root,negative_dataset='date_validation_maa_bom')
    saved=json.loads((root/'runs'/RUN/'run.json').read_text())
    assert saved['source_issue']['raw_description']==KEY5
    assert scopes[0]['origin_code']=='MAA' and scopes[0]['departure_offset_days']==12
    assert saved['live_negative_selection']['source_dataset']=='date_validation_maa_bom'
    assert 'agent4_live_executable_zip' not in saved['artifacts']
