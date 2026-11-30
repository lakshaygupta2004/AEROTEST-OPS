from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from agent_platform.services import structured_llm


class FakeChatModel:
    def __init__(self, content):
        self.content = content

    def invoke(self, messages):
        return SimpleNamespace(content=self.content)


def _refuse_connection(*args, **kwargs):
    raise ConnectionRefusedError()


def _configure_model(monkeypatch, response):
    monkeypatch.setattr(structured_llm, "OPENAI_API_KEY", "local-test-key")
    monkeypatch.setattr(structured_llm, "OPENAI_BASE_URL", "")
    monkeypatch.setattr(
        structured_llm,
        "ChatOpenAI",
        lambda **_: FakeChatModel(response),
    )


def test_plain_text_chat_response_is_trimmed(monkeypatch):
    _configure_model(monkeypatch, "  The run has three requirements.  ")

    result = structured_llm.invoke_plain_text("Answer plainly.", {"question": "How many?"})

    assert result == "The run has three requirements."


def test_plain_text_chat_uses_configured_openai_compatible_base_url(monkeypatch):
    captured = {}
    monkeypatch.setattr(structured_llm, "OPENAI_API_KEY", "local-test-key")
    monkeypatch.setattr(
        structured_llm,
        "OPENAI_BASE_URL",
        "http://127.0.0.1:4000/v1",
    )
    monkeypatch.setattr(structured_llm.socket, "create_connection", lambda *args, **kwargs: nullcontext())

    def create_model(**kwargs):
        captured.update(kwargs)
        return FakeChatModel("Local compatible proxy response.")

    monkeypatch.setattr(structured_llm, "ChatOpenAI", create_model)

    result = structured_llm.invoke_plain_text("Answer plainly.", {"question": "Test"})

    assert result == "Local compatible proxy response."
    assert captured["base_url"] == "http://127.0.0.1:4000/v1"
    assert captured["api_key"] == "local-test-key"


def test_local_proxy_status_reports_unavailable_without_exposing_endpoint(monkeypatch):
    monkeypatch.setattr(structured_llm, "OPENAI_API_KEY", "local-test-key")
    monkeypatch.setattr(structured_llm, "OPENAI_BASE_URL", "http://127.0.0.1:4000/v1")
    monkeypatch.setattr(
        structured_llm.socket,
        "create_connection",
        _refuse_connection,
    )

    status = structured_llm.model_endpoint_status()

    assert status == {
        "status": "unavailable",
        "message": "The local AI proxy is unavailable. Start the proxy, then retry.",
    }


def test_local_proxy_failure_fails_before_invoking_model(monkeypatch):
    monkeypatch.setattr(structured_llm, "OPENAI_API_KEY", "local-test-key")
    monkeypatch.setattr(structured_llm, "OPENAI_BASE_URL", "http://127.0.0.1:4000/v1")
    monkeypatch.setattr(
        structured_llm.socket,
        "create_connection",
        _refuse_connection,
    )
    monkeypatch.setattr(
        structured_llm,
        "ChatOpenAI",
        lambda **_: pytest.fail("The model should not be invoked when the proxy is unavailable."),
    )

    with pytest.raises(RuntimeError, match="local AI proxy is unavailable"):
        structured_llm.invoke_plain_text("Answer plainly.", {"question": "Test"})


@pytest.mark.parametrize(
    "response",
    [
        "<p>The run has three requirements.</p>",
        "**The run has three requirements.**",
        "- Three requirements",
    ],
)
def test_plain_text_chat_rejects_markup_and_markdown(monkeypatch, response):
    _configure_model(monkeypatch, response)

    with pytest.raises(ValueError, match="plain English"):
        structured_llm.invoke_plain_text("Answer plainly.", {"question": "How many?"})
