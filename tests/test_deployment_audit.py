import httpx
import pytest

from tools.verify_deployment import ReadRetryClient, token


def test_only_get_retries_transient_transport_failures(monkeypatch):
    monkeypatch.setattr('tools.verify_deployment.time.sleep', lambda _: None)
    calls = []
    def transport(request):
        calls.append(request.method)
        if len(calls) == 1:
            raise httpx.ReadError('interrupted', request=request)
        return httpx.Response(200, text='ready')
    with ReadRetryClient(transport=httpx.MockTransport(transport)) as client:
        assert client.get('https://example.invalid').text == 'ready'
    assert calls == ['GET', 'GET']


def test_post_is_never_automatically_retried(monkeypatch):
    monkeypatch.setattr('tools.verify_deployment.time.sleep', lambda _: None)
    calls = []
    def transport(request):
        calls.append(request.method)
        raise httpx.ReadError('interrupted', request=request)
    with ReadRetryClient(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(httpx.ReadError):
            client.post('https://example.invalid', data={'csrf_token': 'fixture'})
    assert calls == ['POST']


def test_get_retry_count_is_bounded(monkeypatch):
    monkeypatch.setattr('tools.verify_deployment.time.sleep', lambda _: None)
    calls = []
    def transport(request):
        calls.append(request.method)
        raise httpx.ReadError('interrupted', request=request)
    with ReadRetryClient(transport=httpx.MockTransport(transport)) as client:
        with pytest.raises(httpx.ReadError):
            client.get('https://example.invalid')
    assert len(calls) == 3


def test_missing_csrf_stops_audit():
    with pytest.raises(ValueError, match='CSRF'):
        token('<html>No form</html>')
    assert token('<input name="csrf_token" value="fixture">') == 'fixture'
