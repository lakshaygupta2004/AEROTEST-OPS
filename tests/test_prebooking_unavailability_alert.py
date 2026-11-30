from types import SimpleNamespace

import pytest

from agent_platform.services.public_prebooking import _Blocked, _login_popup_outcome


def dialog(text, visible=True):
    return SimpleNamespace(text=text, is_displayed=lambda: visible)


def driver(*dialogs):
    return SimpleNamespace(find_elements=lambda *args: list(dialogs))


def test_actual_unavailability_alert_is_not_missing_login():
    alert = dialog('Fare Unavailability Alert\nFlight selected by you is not available, please search again.\nOk')
    with pytest.raises(_Blocked) as error:
        _login_popup_outcome(driver(alert))
    assert error.value.status == 'BLOCKED_FARE_UNAVAILABLE'
    assert 'search again' in str(error.value)


def test_visible_login_is_returned_unchanged():
    login = dialog('Login Username Password')
    assert _login_popup_outcome(driver(login)) is login


def test_hidden_stale_alert_does_not_block_login():
    alert = dialog('Fare Unavailability Alert Flight selected by you is not available', False)
    login = dialog('Login Username Password')
    assert _login_popup_outcome(driver(alert, login)) is login


@pytest.mark.parametrize('text', ['', 'Fare options Some fares are not available', 'Fare Unavailability Alert', 'Flight selected by you is not available'])
def test_unrelated_or_incomplete_text_does_not_invent_unavailability(text):
    assert _login_popup_outcome(driver(dialog(text))) is False


def test_actual_alert_takes_precedence_over_login_container():
    alert = dialog('Fare Unavailability Alert\nFlight selected by you is not available')
    with pytest.raises(_Blocked):
        _login_popup_outcome(driver(dialog('Login'), alert))
