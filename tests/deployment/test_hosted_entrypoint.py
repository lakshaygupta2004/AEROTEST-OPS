import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location('render_entrypoint', ROOT / 'deployment/render/entrypoint.py')
entrypoint = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(entrypoint)


def test_single_worker_and_bounded_timeout():
    command = entrypoint.gunicorn_command('10000')
    assert command[command.index('--workers') + 1] == '1'
    assert command[command.index('--threads') + 1] == '2'
    assert command[command.index('--timeout') + 1] == '420'
    assert '0.0.0.0:10000' in command
    assert 'ui.app:app' in command


@pytest.mark.parametrize('port', ['', '0', '65536', '10000; echo unsafe', '-1', 'abc'])
def test_invalid_port_rejected(port):
    with pytest.raises(ValueError):
        entrypoint.gunicorn_command(port)


def test_stop_only_targets_owned_process():
    calls = []
    process = SimpleNamespace(poll=lambda: None, terminate=lambda: calls.append('terminate'),
                              wait=lambda timeout: calls.append(('wait', timeout)))
    entrypoint.stop(process)
    assert calls == ['terminate', ('wait', 15)]
    entrypoint.stop(None)


def test_container_uses_nonroot_and_external_actions_off():
    dockerfile = (ROOT / 'deployment/render/Dockerfile').read_text()
    assert 'USER app' in dockerfile
    for flag in ['JIRA', 'OPENAI', 'IRCTC', 'SEARCH', 'LOGIN_POPUP', 'BOOKING', 'PAYMENT', 'CANCELLATION', 'REFUND']:
        assert f'AEROTEST_LIVE_{flag}_ENABLED=false' in dockerfile
    ignored = (ROOT / '.dockerignore').read_text().splitlines()
    assert '.env' in ignored
    assert 'runs' in ignored
    assert 'java-automation/src/test/resources/config.properties' in ignored
