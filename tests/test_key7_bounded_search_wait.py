import ast
import re
from types import SimpleNamespace

import pytest
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.common.by import By

from agent_platform.services.agent4_live_key6 import _build_story_live_files


def observer(scope, created):
    files = _build_story_live_files('KEY-7', 'KEY-7-TC-001', {'story_id': 'KEY-7'})
    source = files['tests/test_live_irctc.py']
    node = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == '_observe_search')
    def new_wait(driver, seconds):
        created.append(seconds)
        return driver.wait
    namespace = {'SCOPE': scope, 'WebDriverWait': new_wait, 'By': By, 're': re, 'TimeoutException': TimeoutException}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node], type_ignores=[])), 'generated_search', 'exec'), namespace)
    return namespace['_observe_search']


@pytest.mark.parametrize('story,approved,expected', [('KEY-7', True, [90]), ('KEY-7', False, []), ('KEY-6', True, []), ('KEY-1', True, [])])
def test_only_authorized_key7_gets_bounded_extended_wait(story, approved, expected):
    created = []
    driver = SimpleNamespace(current_url='https://www.air.irctc.co.in/onewaytrip', find_element=lambda *a: SimpleNamespace(text='View Prices'), find_elements=lambda *a: [])
    wait = SimpleNamespace(until=lambda predicate: predicate(driver))
    driver.wait = wait
    assert observer({'story_id': story, 'prebooking_authorized': approved}, created)(driver, wait) == 'RESULTS_WITH_FLIGHT_CARDS'
    assert created == expected


def test_expired_extended_wait_is_not_a_pass():
    created = []
    def expire(predicate):
        raise TimeoutException()
    driver = SimpleNamespace(wait=SimpleNamespace(until=expire))
    assert observer({'story_id': 'KEY-7', 'prebooking_authorized': True}, created)(driver, None) == 'UNRECOGNIZED'
    assert created == [90]
