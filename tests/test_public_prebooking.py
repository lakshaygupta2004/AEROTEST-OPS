from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from selenium.common.exceptions import ElementClickInterceptedException

from agent_platform.services.public_prebooking import (
    _click, inspect_public_prebooking, parse_fare, parse_flight, select_lowest,
)


FLIGHT = "Example Air\nEA-123\n09:10\nMumbai (BOM)\n11:25\nNew Delhi (DEL)\n2h 15m\n0 Stop\n₹ 6,500\nVIEW PRICES"


def test_parse_current_flight_details_without_fixed_inventory():
    value = parse_flight(FLIGHT)
    assert value['airline'] == 'Example Air'
    assert value['flight'] == 'EA-123'
    assert value['departure'] == '09:10' and value['arrival'] == '11:25'
    assert value['stops'] == 0 and value['duration'] == '2h 15m'
    assert value['price'] == 6500


@pytest.mark.parametrize('text', ['No flights available', FLIGHT.replace('₹ 6,500', ''), FLIGHT.replace('2h 15m', '')])
def test_missing_flight_details_never_pass(text):
    with pytest.raises(ValueError):
        parse_flight(text)


def test_fare_names_prices_and_dynamic_lowest_selection():
    first = parse_fare('Economy Flex\n₹ 7,000\nBOOK NOW')
    second = parse_fare('Economy Saver\n₹ 6,500\nBOOK NOW')
    assert select_lowest([first, second]) == second
    assert select_lowest([second, first]) == second
    with pytest.raises(ValueError):
        select_lowest([])
    with pytest.raises(ValueError):
        parse_fare('₹ 0\nBOOK NOW')


@pytest.mark.parametrize('authorized,reviewer', [(False,'Reviewer'),(True,'')])
def test_no_browser_interaction_without_explicit_authorization(tmp_path, authorized, reviewer):
    with pytest.raises(ValueError, match='authorization'):
        inspect_public_prebooking(None,tmp_path,'KEY-1-TC-001',authorized=authorized,reviewer=reviewer)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('url', ['https://example.test/onewaytrip','http://www.air.irctc.co.in/onewaytrip','https://www.air.irctc.co.in/payment','https://www.air.irctc.co.in/roundtrip'])
def test_prebooking_stops_outside_approved_results_boundary(tmp_path,url):
    with pytest.raises(ValueError,match='one-way public Results'):
        inspect_public_prebooking(SimpleNamespace(current_url=url),tmp_path,'KEY-1-TC-001',authorized=True,reviewer='Reviewer')
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('filter_control,inside_filter,allowed', [(True,True,True),(True,False,False),(False,True,False)])
def test_dom_assistance_is_limited_to_explicit_filter_controls(filter_control,inside_filter,allowed):
    driver=Mock()
    driver.execute_script.return_value=inside_filter
    element=Mock()
    element.is_displayed.return_value=True
    element.is_enabled.return_value=True
    element.click.side_effect=ElementClickInterceptedException('sticky filter')
    if allowed:
        assert _click(driver,element,filter_control=filter_control)=='DOM_ASSISTED_STICKY_FILTER'
        driver.execute_script.assert_any_call('arguments[0].click();',element)
    else:
        with pytest.raises(ElementClickInterceptedException):
            _click(driver,element,filter_control=filter_control)
        assert not any(call.args[0]=='arguments[0].click();' for call in driver.execute_script.call_args_list)


def test_evidence_identifier_cannot_escape_report_directory(tmp_path):
    with pytest.raises(ValueError,match='identifier'):
        inspect_public_prebooking(None,tmp_path,'../../escape',authorized=True,reviewer='Reviewer')
